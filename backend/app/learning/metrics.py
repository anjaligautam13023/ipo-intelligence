from __future__ import annotations

import datetime as dt
from collections import Counter
from typing import Any, Sequence

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models import IpoPredictionError, ModelPerformance, ModelVersion

log = get_logger(__name__)

SEGMENT_KEYS = ("subscription_band", "issue_size_band", "sector", "market_regime")


def summarise(errors: Sequence[IpoPredictionError]) -> dict[str, Any]:
    """Aggregate error rows into the performance metrics the platform reports."""
    if not errors:
        return {
            "n_observations": 0,
            "mae": None,
            "rmse": None,
            "mean_error": None,
            "median_absolute_error": None,
            "directional_accuracy": None,
            "scenario_classification_accuracy": None,
            "interval_coverage": None,
            "interval_nominal_coverage": None,
            "r2": None,
        }

    err = np.array([e.error_pct_points for e in errors], dtype=float)
    actual = np.array([e.actual_gain_pct for e in errors], dtype=float)
    predicted = np.array([e.predicted_gain_pct for e in errors], dtype=float)

    direction = [e.direction_correct for e in errors if e.direction_correct is not None]
    bracket = [e.scenario_bracketed for e in errors if e.scenario_bracketed is not None]
    covered = [e.interval_covered for e in errors if e.interval_covered is not None]
    nominal = [
        e.prediction.interval_nominal_coverage
        for e in errors
        if e.prediction is not None and e.prediction.interval_nominal_coverage is not None
    ]

    sst = float(((actual - actual.mean()) ** 2).sum())
    sse = float(((actual - predicted) ** 2).sum())

    return {
        "n_observations": len(errors),
        "mae": round(float(np.mean(np.abs(err))), 4),
        "rmse": round(float(np.sqrt(np.mean(err**2))), 4),
        "mean_error": round(float(np.mean(err)), 4),
        "median_absolute_error": round(float(np.median(np.abs(err))), 4),
        "directional_accuracy": round(float(np.mean(direction)), 4) if direction else None,
        "scenario_classification_accuracy": round(float(np.mean(bracket)), 4) if bracket else None,
        "interval_coverage": round(float(np.mean(covered)), 4) if covered else None,
        "interval_nominal_coverage": round(float(np.mean(nominal)), 4) if nominal else None,
        "r2": round(1.0 - sse / sst, 4) if sst > 0 else None,
    }


def attribution_counts(errors: Sequence[IpoPredictionError]) -> dict[str, int]:
    counter: Counter[str] = Counter()
    for e in errors:
        for item in e.attribution or []:
            code = item.get("code") if isinstance(item, dict) else None
            if code:
                counter[code] += 1
    return dict(counter.most_common())


def errors_for(
    session: Session, model_version_id: int | None = None, target: str | None = None
) -> list[IpoPredictionError]:
    stmt = select(IpoPredictionError)
    if model_version_id is not None:
        stmt = stmt.where(IpoPredictionError.model_version_id == model_version_id)
    if target is not None:
        stmt = stmt.where(IpoPredictionError.target == target)
    return list(session.scalars(stmt.order_by(IpoPredictionError.id.asc())).all())


def recompute_performance(
    session: Session, model_version: ModelVersion, target: str | None = None
) -> list[ModelPerformance]:
    """Write a fresh ModelPerformance row set for one model version.

    Rows are appended with an `evaluated_at` stamp rather than updated in place, so the
    accuracy trend over time stays inspectable.
    """
    target = target or model_version.target
    errors = errors_for(session, model_version.id, target)
    now = dt.datetime.now(dt.timezone.utc)
    written: list[ModelPerformance] = []

    overall = summarise(errors)
    written.append(
        _write(
            session,
            model_version,
            target,
            now,
            "overall",
            None,
            overall,
            {"attribution_counts": attribution_counts(errors)},
        )
    )

    for key in SEGMENT_KEYS:
        buckets: dict[str, list[IpoPredictionError]] = {}
        for e in errors:
            value = (e.segment_tags or {}).get(key) or "unknown"
            buckets.setdefault(value, []).append(e)
        for value, group in sorted(buckets.items()):
            written.append(
                _write(
                    session,
                    model_version,
                    target,
                    now,
                    key,
                    value,
                    summarise(group),
                    {"attribution_counts": attribution_counts(group)},
                )
            )

    session.flush()
    log.info(
        "Recomputed performance for %s on %s: n=%s mae=%s",
        model_version.label,
        target,
        overall["n_observations"],
        overall["mae"],
    )
    return written


def _write(
    session: Session,
    model_version: ModelVersion,
    target: str,
    now: dt.datetime,
    segment_key: str,
    segment_value: str | None,
    metrics: dict[str, Any],
    details: dict[str, Any],
) -> ModelPerformance:
    row = ModelPerformance(
        model_version_id=model_version.id,
        target=target,
        evaluated_at=now,
        segment_key=segment_key,
        segment_value=segment_value,
        n_observations=metrics["n_observations"],
        mae=metrics["mae"],
        rmse=metrics["rmse"],
        mean_error=metrics["mean_error"],
        median_absolute_error=metrics["median_absolute_error"],
        directional_accuracy=metrics["directional_accuracy"],
        scenario_classification_accuracy=metrics["scenario_classification_accuracy"],
        interval_coverage=metrics["interval_coverage"],
        interval_nominal_coverage=metrics["interval_nominal_coverage"],
        r2=metrics["r2"],
        details=details,
    )
    session.add(row)
    return row


def latest_performance(
    session: Session,
    model_version_id: int,
    target: str,
    segment_key: str = "overall",
) -> ModelPerformance | None:
    return session.scalars(
        select(ModelPerformance)
        .where(
            ModelPerformance.model_version_id == model_version_id,
            ModelPerformance.target == target,
            ModelPerformance.segment_key == segment_key,
        )
        .order_by(ModelPerformance.evaluated_at.desc(), ModelPerformance.id.desc())
    ).first()


def performance_trend(
    session: Session, target: str, segment_key: str = "overall"
) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(ModelPerformance)
        .where(ModelPerformance.target == target, ModelPerformance.segment_key == segment_key)
        .order_by(ModelPerformance.evaluated_at.asc())
    ).all()
    out = []
    for r in rows:
        mv = session.get(ModelVersion, r.model_version_id)
        out.append(
            {
                "evaluated_at": r.evaluated_at.isoformat(),
                "model": mv.label if mv else None,
                "model_kind": str(mv.kind) if mv else None,
                "segment_value": r.segment_value,
                "n_observations": r.n_observations,
                "mae": r.mae,
                "rmse": r.rmse,
                "mean_error": r.mean_error,
                "directional_accuracy": r.directional_accuracy,
                "interval_coverage": r.interval_coverage,
                "interval_nominal_coverage": r.interval_nominal_coverage,
            }
        )
    return out
