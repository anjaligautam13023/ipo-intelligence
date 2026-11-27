from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np
from sqlalchemy.orm import Session

from app.core.enums import PredictionTarget
from app.core.logging import get_logger
from app.ml.dataset import FeatureRow, build_training_rows
from app.prediction.calibration import (
    MIN_CALIBRATION_OBSERVATIONS,
    SCENARIO_QUANTILES,
    fit_calibration,
    fit_gmp_calibration,
)

log = get_logger(__name__)


@dataclass
class BacktestPoint:
    ipo_id: int
    slug: str
    listing_date: dt.date | None
    composite_score: float | None
    predicted_gain_pct: float | None
    actual_gain_pct: float
    error_pct_points: float | None
    interval_lower: float | None
    interval_upper: float | None
    interval_covered: bool | None
    scenario_bracketed: bool | None
    training_observations: int
    segments: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ipo_id": self.ipo_id,
            "slug": self.slug,
            "listing_date": self.listing_date.isoformat() if self.listing_date else None,
            "composite_score": self.composite_score,
            "predicted_gain_pct": self.predicted_gain_pct,
            "actual_gain_pct": self.actual_gain_pct,
            "error_pct_points": self.error_pct_points,
            "interval_lower": self.interval_lower,
            "interval_upper": self.interval_upper,
            "interval_covered": self.interval_covered,
            "scenario_bracketed": self.scenario_bracketed,
            "training_observations": self.training_observations,
            "segments": self.segments,
        }


@dataclass
class BacktestReport:
    target: str
    model: str
    n_evaluated: int
    n_skipped: int
    mae: float | None
    rmse: float | None
    mean_error: float | None
    directional_accuracy: float | None
    interval_coverage: float | None
    interval_nominal_coverage: float | None
    scenario_bracket_rate: float | None
    points: list[BacktestPoint] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    segment_metrics: dict[str, dict[str, Any]] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "model": self.model,
            "n_evaluated": self.n_evaluated,
            "n_skipped": self.n_skipped,
            "mae": self.mae,
            "rmse": self.rmse,
            "mean_error": self.mean_error,
            "directional_accuracy": self.directional_accuracy,
            "interval_coverage": self.interval_coverage,
            "interval_nominal_coverage": self.interval_nominal_coverage,
            "scenario_bracket_rate": self.scenario_bracket_rate,
            "segment_metrics": self.segment_metrics,
            "points": [p.as_dict() for p in self.points],
            "skipped": self.skipped,
        }


def _aggregate(points: Sequence[BacktestPoint]) -> dict[str, Any]:
    scored = [p for p in points if p.predicted_gain_pct is not None]
    if not scored:
        return {
            "n": 0,
            "mae": None,
            "rmse": None,
            "mean_error": None,
            "directional_accuracy": None,
            "interval_coverage": None,
            "scenario_bracket_rate": None,
        }
    errors = np.array([p.error_pct_points for p in scored], dtype=float)
    actual = np.array([p.actual_gain_pct for p in scored], dtype=float)
    predicted = np.array([p.predicted_gain_pct for p in scored], dtype=float)
    covered = [p.interval_covered for p in scored if p.interval_covered is not None]
    bracketed = [p.scenario_bracketed for p in scored if p.scenario_bracketed is not None]
    return {
        "n": len(scored),
        "mae": round(float(np.mean(np.abs(errors))), 4),
        "rmse": round(float(np.sqrt(np.mean(errors**2))), 4),
        "mean_error": round(float(np.mean(errors)), 4),
        "directional_accuracy": round(float(np.mean((actual > 0) == (predicted > 0))), 4),
        "interval_coverage": round(float(np.mean(covered)), 4) if covered else None,
        "scenario_bracket_rate": round(float(np.mean(bracketed)), 4) if bracketed else None,
    }


def walk_forward_scoring_backtest(
    rows: Sequence[FeatureRow],
    target: str = str(PredictionTarget.LISTING_OPEN_GAIN),
    *,
    use_gmp: bool = False,
    min_history: int = MIN_CALIBRATION_OBSERVATIONS,
) -> BacktestReport:
    """Re-predict every historical IPO using only IPOs that had already listed.

    For each observation the calibration is refitted on strictly earlier listings, so
    the reported error is what the platform would have produced at the time.
    """
    usable = [
        r
        for r in rows
        if r.targets.get(target) is not None and r.listing_date is not None
    ]
    usable.sort(key=lambda r: (r.listing_date, r.ipo_id))

    points: list[BacktestPoint] = []
    skipped: list[dict[str, Any]] = []
    nominal: float | None = None

    for i, row in enumerate(usable):
        history = usable[:i]
        if len(history) < min_history:
            skipped.append(
                {
                    "slug": row.slug,
                    "listing_date": row.listing_date.isoformat(),
                    "reason": f"only {len(history)} prior verified listing(s), "
                    f"{min_history} required",
                }
            )
            continue

        cal = fit_calibration(history, target)
        if not cal.available:
            skipped.append(
                {
                    "slug": row.slug,
                    "listing_date": row.listing_date.isoformat(),
                    "reason": cal.unavailable_reason or "calibration unavailable",
                }
            )
            continue
        nominal = cal.interval_coverage

        predicted = cal.predict(row.composite_score)
        if use_gmp:
            gcal = fit_gmp_calibration(history, target)
            gmp_pct = row.gmp_features.get("gmp_latest_pct")
            if gcal.available and gcal.improves_on_baseline and gmp_pct is not None:
                alt = gcal.predict(row.composite_score, gmp_pct)
                if alt is not None:
                    predicted = cal.clip_to_history(alt)

        actual = float(row.targets[target])
        if predicted is None:
            skipped.append(
                {
                    "slug": row.slug,
                    "listing_date": row.listing_date.isoformat(),
                    "reason": "no composite score, so no point estimate",
                }
            )
            continue

        lower, upper = cal.interval(predicted)
        bear, bull = cal.scenarios(predicted)
        points.append(
            BacktestPoint(
                ipo_id=row.ipo_id,
                slug=row.slug,
                listing_date=row.listing_date,
                composite_score=row.composite_score,
                predicted_gain_pct=round(predicted, 4),
                actual_gain_pct=round(actual, 4),
                error_pct_points=round(actual - predicted, 4),
                interval_lower=None if lower is None else round(lower, 4),
                interval_upper=None if upper is None else round(upper, 4),
                interval_covered=None
                if (lower is None or upper is None)
                else bool(lower <= actual <= upper),
                scenario_bracketed=None
                if (bear is None or bull is None)
                else bool(bear <= actual <= bull),
                training_observations=cal.n_observations,
                segments=row.segments,
            )
        )

    overall = _aggregate(points)
    segment_metrics: dict[str, dict[str, Any]] = {}
    for key in ("sector", "subscription_band", "issue_size_band", "market_regime"):
        buckets: dict[str, list[BacktestPoint]] = {}
        for p in points:
            buckets.setdefault(p.segments.get(key, "unknown"), []).append(p)
        segment_metrics[key] = {k: _aggregate(v) for k, v in sorted(buckets.items())}

    return BacktestReport(
        target=target,
        model="transparent_scoring+gmp" if use_gmp else "transparent_scoring",
        n_evaluated=overall["n"],
        n_skipped=len(skipped),
        mae=overall["mae"],
        rmse=overall["rmse"],
        mean_error=overall["mean_error"],
        directional_accuracy=overall["directional_accuracy"],
        interval_coverage=overall["interval_coverage"],
        interval_nominal_coverage=nominal,
        scenario_bracket_rate=overall["scenario_bracket_rate"],
        points=points,
        skipped=skipped,
        segment_metrics=segment_metrics,
    )


def run_backtest(
    session: Session,
    target: str = str(PredictionTarget.LISTING_OPEN_GAIN),
    *,
    use_gmp: bool = False,
) -> BacktestReport:
    rows = build_training_rows(session)
    return walk_forward_scoring_backtest(rows, target, use_gmp=use_gmp)


def compare_gmp_contribution(
    session: Session, target: str = str(PredictionTarget.LISTING_OPEN_GAIN)
) -> dict[str, Any]:
    """Measure whether the unofficial GMP signal improves out-of-sample error."""
    rows = build_training_rows(session)
    without = walk_forward_scoring_backtest(rows, target, use_gmp=False)
    with_gmp = walk_forward_scoring_backtest(rows, target, use_gmp=True)
    verdict = "insufficient_data"
    if without.mae is not None and with_gmp.mae is not None:
        verdict = "gmp_helps" if with_gmp.mae < without.mae else "gmp_does_not_help"
    return {
        "target": target,
        "scenario_quantiles": list(SCENARIO_QUANTILES),
        "without_gmp": {"mae": without.mae, "n": without.n_evaluated},
        "with_gmp": {"mae": with_gmp.mae, "n": with_gmp.n_evaluated},
        "verdict": verdict,
        "note": "Grey market premium is unofficial data; it is used in predictions only "
        "while this comparison shows it lowers out-of-sample error.",
    }
