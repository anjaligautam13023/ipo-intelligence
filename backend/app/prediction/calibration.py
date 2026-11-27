from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from statistics import mean, pstdev
from typing import Any, Sequence

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.ml.dataset import FeatureRow, build_training_rows, rows_with_target

log = get_logger(__name__)

#: Verified outcomes needed before a score can be mapped to a percentage at all.
MIN_CALIBRATION_OBSERVATIONS = 30
#: Verified outcomes needed before the score slope is trusted over the plain mean.
MIN_SLOPE_OBSERVATIONS = 40
#: Nominal coverage of the reported prediction interval.
DEFAULT_INTERVAL_COVERAGE = 0.80
#: Residual quantiles used for the bearish and bullish scenarios.
SCENARIO_QUANTILES = (0.15, 0.85)


def _quantile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = q * (len(ordered) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    frac = pos - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


def _ols(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float, float] | None:
    """Least-squares fit of y = a + b*x. Returns (a, b, r_squared)."""
    n = len(xs)
    if n < 2:
        return None
    mx, my = mean(xs), mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    b = sxy / sxx
    a = my - b * mx
    sst = sum((y - my) ** 2 for y in ys)
    sse = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys))
    r2 = 1.0 - sse / sst if sst > 0 else 0.0
    return a, b, r2


@dataclass
class Calibration:
    """Maps the transparent composite score to a listing-gain percentage.

    The mapping exists only where verified listing outcomes support it. With fewer
    than `MIN_CALIBRATION_OBSERVATIONS` verified results the calibration is marked
    unavailable, and the prediction service refuses to publish a number rather than
    inventing one.
    """

    target: str
    available: bool
    n_observations: int
    mode: str
    intercept: float | None = None
    slope: float | None = None
    r_squared: float | None = None
    historical_mean: float | None = None
    historical_sd: float | None = None
    historical_min: float | None = None
    historical_max: float | None = None
    residual_quantiles: dict[str, float] = field(default_factory=dict)
    interval_coverage: float = DEFAULT_INTERVAL_COVERAGE
    train_start: dt.date | None = None
    train_end: dt.date | None = None
    unavailable_reason: str | None = None
    notes: list[str] = field(default_factory=list)
    #: Set when a promoted ML model supplies the point estimate. The residual quantiles
    #: still come from that model's own chronological backtest, never from its training fit.
    point_override: float | None = None
    model_label: str | None = None

    def predict(self, score: float | None) -> float | None:
        if not self.available:
            return None
        if self.mode == "ml_model":
            return None if self.point_override is None else self.clip_to_history(self.point_override)
        if self.mode == "score_regression" and score is not None:
            assert self.intercept is not None and self.slope is not None
            value = self.intercept + self.slope * score
        elif self.historical_mean is not None:
            value = self.historical_mean
        else:
            return None
        return self.clip_to_history(value)

    def clip_to_history(self, value: float) -> float:
        """Keep the point estimate inside the range history actually supports."""
        if self.historical_min is None or self.historical_max is None:
            return value
        sd = self.historical_sd or 0.0
        return max(self.historical_min - sd, min(self.historical_max + sd, value))

    def residual(self, q: float) -> float | None:
        return self.residual_quantiles.get(f"{q:.2f}")

    def interval(self, point: float) -> tuple[float | None, float | None]:
        lo_q = (1.0 - self.interval_coverage) / 2.0
        hi_q = 1.0 - lo_q
        lo, hi = self.residual(lo_q), self.residual(hi_q)
        return (
            None if lo is None else point + lo,
            None if hi is None else point + hi,
        )

    def scenarios(self, point: float) -> tuple[float | None, float | None]:
        lo, hi = SCENARIO_QUANTILES
        rl, rh = self.residual(lo), self.residual(hi)
        return (
            None if rl is None else point + rl,
            None if rh is None else point + rh,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "available": self.available,
            "mode": self.mode,
            "n_observations": self.n_observations,
            "intercept": self.intercept,
            "slope": self.slope,
            "r_squared": self.r_squared,
            "historical_mean": self.historical_mean,
            "historical_sd": self.historical_sd,
            "historical_min": self.historical_min,
            "historical_max": self.historical_max,
            "residual_quantiles": self.residual_quantiles,
            "interval_coverage": self.interval_coverage,
            "train_start": self.train_start.isoformat() if self.train_start else None,
            "train_end": self.train_end.isoformat() if self.train_end else None,
            "unavailable_reason": self.unavailable_reason,
            "notes": self.notes,
            "min_observations_required": MIN_CALIBRATION_OBSERVATIONS,
            "point_override": self.point_override,
            "model_label": self.model_label,
        }


def unavailable(target: str, n: int, reason: str) -> Calibration:
    return Calibration(
        target=target,
        available=False,
        n_observations=n,
        mode="unavailable",
        unavailable_reason=reason,
    )


def fit_calibration(
    rows: Sequence[FeatureRow],
    target: str,
    *,
    interval_coverage: float = DEFAULT_INTERVAL_COVERAGE,
) -> Calibration:
    """Fit the score-to-gain mapping on verified historical outcomes.

    Residuals are collected leave-one-out, so the quantiles that drive the prediction
    interval and the scenarios describe out-of-sample error rather than in-sample fit.
    """
    usable = [r for r in rows_with_target(rows, target) if r.composite_score is not None]
    n = len(usable)

    if n < MIN_CALIBRATION_OBSERVATIONS:
        return unavailable(
            target,
            n,
            f"Only {n} verified listing outcome(s) with a composite score are available; "
            f"{MIN_CALIBRATION_OBSERVATIONS} are required before a score can be mapped to a "
            "gain percentage.",
        )

    xs = [float(r.composite_score) for r in usable]
    ys = [float(r.targets[target]) for r in usable]
    dates = [r.listing_date for r in usable if r.listing_date]

    hist_mean = mean(ys)
    hist_sd = pstdev(ys) if n >= 2 else 0.0

    notes: list[str] = []
    fit = _ols(xs, ys) if n >= MIN_SLOPE_OBSERVATIONS else None
    if fit is None:
        mode = "historical_mean"
        intercept, slope, r2 = hist_mean, 0.0, 0.0
        if n < MIN_SLOPE_OBSERVATIONS:
            notes.append(
                f"{n} observations is below the {MIN_SLOPE_OBSERVATIONS} needed to trust a "
                "score slope, so the mapping is the historical mean and the score does not "
                "move the point estimate yet."
            )
    else:
        intercept, slope, r2 = fit
        mode = "score_regression"
        if r2 < 0.02:
            mode = "historical_mean"
            notes.append(
                f"The score explains only {r2 * 100:.1f}% of the variance in outcomes, so the "
                "mapping falls back to the historical mean rather than pretending the slope "
                "is informative."
            )

    residuals: list[float] = []
    for i in range(n):
        xs_loo = xs[:i] + xs[i + 1 :]
        ys_loo = ys[:i] + ys[i + 1 :]
        if mode == "score_regression":
            loo = _ols(xs_loo, ys_loo)
            pred = (loo[0] + loo[1] * xs[i]) if loo else mean(ys_loo)
        else:
            pred = mean(ys_loo)
        residuals.append(ys[i] - pred)

    quantiles: dict[str, float] = {}
    lo_q = (1.0 - interval_coverage) / 2.0
    for q in sorted({lo_q, 1.0 - lo_q, *SCENARIO_QUANTILES, 0.5}):
        v = _quantile(residuals, q)
        if v is not None:
            quantiles[f"{q:.2f}"] = round(v, 4)

    return Calibration(
        target=target,
        available=True,
        n_observations=n,
        mode=mode,
        intercept=round(intercept, 6),
        slope=round(slope, 6),
        r_squared=round(r2, 6),
        historical_mean=round(hist_mean, 4),
        historical_sd=round(hist_sd, 4),
        historical_min=round(min(ys), 4),
        historical_max=round(max(ys), 4),
        residual_quantiles=quantiles,
        interval_coverage=interval_coverage,
        train_start=min(dates) if dates else None,
        train_end=max(dates) if dates else None,
        notes=notes,
    )


def ml_calibration(
    target: str,
    *,
    point: float,
    residual_payload: dict[str, Any] | None,
    model_label: str,
) -> Calibration:
    """Wrap a promoted ML model's point estimate in the shared calibration interface.

    `residual_payload` must come from that model's chronological backtest. Without it
    the calibration is unavailable, so an ML model cannot publish an interval it has
    never had measured.
    """
    payload = residual_payload or {}
    quantiles = {str(k): float(v) for k, v in (payload.get("residual_quantiles") or {}).items()}
    n = int(payload.get("n_observations") or 0)
    if not quantiles or n < MIN_CALIBRATION_OBSERVATIONS:
        return unavailable(
            target,
            n,
            f"Model {model_label} has no out-of-sample residual calibration with at least "
            f"{MIN_CALIBRATION_OBSERVATIONS} observations, so no interval can be reported.",
        )
    return Calibration(
        target=target,
        available=True,
        n_observations=n,
        mode="ml_model",
        point_override=point,
        model_label=model_label,
        historical_mean=payload.get("historical_mean"),
        historical_sd=payload.get("historical_sd"),
        historical_min=payload.get("historical_min"),
        historical_max=payload.get("historical_max"),
        residual_quantiles=quantiles,
        interval_coverage=float(payload.get("interval_coverage") or DEFAULT_INTERVAL_COVERAGE),
        notes=[
            f"Point estimate from promoted model {model_label}; interval and scenarios from "
            "that model's chronological backtest residuals."
        ],
    )


@dataclass
class GmpCalibration:
    """Score-plus-GMP mapping, fitted separately so GMP's effect is measurable.

    The core calibration never sees GMP. This variant adds it as a second regressor
    and records its own out-of-sample residuals, so a backtest can compare the two
    and decide whether the unofficial signal earns its place.
    """

    target: str
    available: bool
    n_observations: int
    intercept: float | None = None
    score_coefficient: float | None = None
    gmp_coefficient: float | None = None
    r_squared: float | None = None
    loo_mae: float | None = None
    baseline_loo_mae: float | None = None
    residual_quantiles: dict[str, float] = field(default_factory=dict)
    interval_coverage: float = DEFAULT_INTERVAL_COVERAGE
    unavailable_reason: str | None = None
    notes: list[str] = field(default_factory=list)

    def predict(self, score: float | None, gmp_pct: float | None) -> float | None:
        if not self.available or score is None or gmp_pct is None:
            return None
        assert self.intercept is not None
        return (
            self.intercept
            + (self.score_coefficient or 0.0) * score
            + (self.gmp_coefficient or 0.0) * gmp_pct
        )

    @property
    def improves_on_baseline(self) -> bool:
        if self.loo_mae is None or self.baseline_loo_mae is None:
            return False
        return self.loo_mae < self.baseline_loo_mae

    def as_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "available": self.available,
            "n_observations": self.n_observations,
            "intercept": self.intercept,
            "score_coefficient": self.score_coefficient,
            "gmp_coefficient": self.gmp_coefficient,
            "r_squared": self.r_squared,
            "loo_mae": self.loo_mae,
            "baseline_loo_mae": self.baseline_loo_mae,
            "improves_on_baseline": self.improves_on_baseline,
            "residual_quantiles": self.residual_quantiles,
            "unavailable_reason": self.unavailable_reason,
            "notes": self.notes,
        }


def _ols2(
    x1: Sequence[float], x2: Sequence[float], ys: Sequence[float]
) -> tuple[float, float, float, float] | None:
    """Least squares for y = a + b*x1 + c*x2 via numpy. Returns (a, b, c, r2)."""
    import numpy as np

    n = len(ys)
    if n < 6:
        return None
    design = np.column_stack([np.ones(n), np.asarray(x1, float), np.asarray(x2, float)])
    y = np.asarray(ys, float)
    if np.linalg.matrix_rank(design) < design.shape[1]:
        return None
    coef, *_ = np.linalg.lstsq(design, y, rcond=None)
    pred = design @ coef
    sst = float(((y - y.mean()) ** 2).sum())
    sse = float(((y - pred) ** 2).sum())
    r2 = 1.0 - sse / sst if sst > 0 else 0.0
    return float(coef[0]), float(coef[1]), float(coef[2]), r2


def fit_gmp_calibration(
    rows: Sequence[FeatureRow],
    target: str,
    *,
    interval_coverage: float = DEFAULT_INTERVAL_COVERAGE,
) -> GmpCalibration:
    """Fit the GMP-aware variant and measure it against the score-only baseline."""
    usable = [
        r
        for r in rows_with_target(rows, target)
        if r.composite_score is not None and r.gmp_features.get("gmp_latest_pct") is not None
    ]
    n = len(usable)
    if n < MIN_CALIBRATION_OBSERVATIONS:
        return GmpCalibration(
            target=target,
            available=False,
            n_observations=n,
            unavailable_reason=(
                f"Only {n} verified outcome(s) also carry a grey market premium reading; "
                f"{MIN_CALIBRATION_OBSERVATIONS} are required before the signal can be used."
            ),
        )

    x1 = [float(r.composite_score) for r in usable]
    x2 = [float(r.gmp_features["gmp_latest_pct"]) for r in usable]
    ys = [float(r.targets[target]) for r in usable]

    fit = _ols2(x1, x2, ys)
    if fit is None:
        return GmpCalibration(
            target=target,
            available=False,
            n_observations=n,
            unavailable_reason="Design matrix is rank deficient; the two regressors are collinear.",
        )
    a, b, c, r2 = fit

    residuals: list[float] = []
    baseline_residuals: list[float] = []
    for i in range(n):
        idx = [j for j in range(n) if j != i]
        loo = _ols2([x1[j] for j in idx], [x2[j] for j in idx], [ys[j] for j in idx])
        pred = (loo[0] + loo[1] * x1[i] + loo[2] * x2[i]) if loo else mean([ys[j] for j in idx])
        residuals.append(ys[i] - pred)

        base = _ols([x1[j] for j in idx], [ys[j] for j in idx])
        base_pred = (base[0] + base[1] * x1[i]) if base else mean([ys[j] for j in idx])
        baseline_residuals.append(ys[i] - base_pred)

    quantiles: dict[str, float] = {}
    lo_q = (1.0 - interval_coverage) / 2.0
    for q in sorted({lo_q, 1.0 - lo_q, *SCENARIO_QUANTILES, 0.5}):
        v = _quantile(residuals, q)
        if v is not None:
            quantiles[f"{q:.2f}"] = round(v, 4)

    loo_mae = mean(abs(r) for r in residuals)
    base_mae = mean(abs(r) for r in baseline_residuals)
    notes: list[str] = [
        "Grey market premium is unofficial data. It is used only because this fit measured "
        "its out-of-sample contribution against the score-only baseline.",
    ]
    if loo_mae >= base_mae:
        notes.append(
            f"This variant did not beat the baseline out of sample "
            f"({loo_mae:.2f} against {base_mae:.2f} MAE), so it is not used for predictions."
        )

    return GmpCalibration(
        target=target,
        available=True,
        n_observations=n,
        intercept=round(a, 6),
        score_coefficient=round(b, 6),
        gmp_coefficient=round(c, 6),
        r_squared=round(r2, 6),
        loo_mae=round(loo_mae, 4),
        baseline_loo_mae=round(base_mae, 4),
        residual_quantiles=quantiles,
        interval_coverage=interval_coverage,
        notes=notes,
    )


def load_calibration(
    session: Session,
    target: str,
    *,
    as_of: dt.date | None = None,
    interval_coverage: float = DEFAULT_INTERVAL_COVERAGE,
) -> Calibration:
    """Fit the calibration from everything verified strictly before `as_of`."""
    rows = build_training_rows(session, listed_before=as_of)
    return fit_calibration(rows, target, interval_coverage=interval_coverage)
