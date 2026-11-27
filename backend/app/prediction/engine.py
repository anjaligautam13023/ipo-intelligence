from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.analysis.evidence import AnalysisBundle
from app.core.enums import Scenario
from app.prediction.calibration import Calibration
from app.prediction.charges import ChargeSchedule, compute_charges
from app.scoring.engine import ScoringResult

PAISE = Decimal("0.01")
SCEN_LOW_LABEL = "15th percentile"
SCEN_HIGH_LABEL = "85th percentile"


def q2(value: Decimal) -> Decimal:
    return value.quantize(PAISE, rounding=ROUND_HALF_UP)


def listing_gain_pct(predicted_price: Decimal, issue_price: Decimal) -> float:
    """((predicted_listing_price - issue_price) / issue_price) * 100."""
    if issue_price <= 0:
        raise ValueError("issue_price must be positive")
    return float((predicted_price - issue_price) / issue_price * Decimal("100"))


def price_from_gain(gain_pct: float, issue_price: Decimal) -> Decimal:
    """Inverse of `listing_gain_pct`, rounded to paise."""
    if issue_price <= 0:
        raise ValueError("issue_price must be positive")
    return q2(issue_price * (Decimal("1") + Decimal(str(gain_pct)) / Decimal("100")))


def gain_per_share(predicted_price: Decimal, issue_price: Decimal) -> Decimal:
    return q2(predicted_price - issue_price)


@dataclass
class ScenarioResult:
    name: str
    gain_pct: float
    listing_price: Decimal
    gain_per_share_inr: Decimal
    gross_profit_per_lot_inr: Decimal | None
    net_profit_per_lot_inr: Decimal | None
    basis: str
    supporting_factors: list[dict[str, Any]] = field(default_factory=list)
    opposing_factors: list[dict[str, Any]] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    evidence_quality: float = 0.0
    charge_breakdown: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "gain_pct": round(self.gain_pct, 4),
            "listing_price": str(self.listing_price),
            "gain_per_share_inr": str(self.gain_per_share_inr),
            "gross_profit_per_lot_inr": None
            if self.gross_profit_per_lot_inr is None
            else str(self.gross_profit_per_lot_inr),
            "net_profit_per_lot_inr": None
            if self.net_profit_per_lot_inr is None
            else str(self.net_profit_per_lot_inr),
            "basis": self.basis,
            "supporting_factors": self.supporting_factors,
            "opposing_factors": self.opposing_factors,
            "assumptions": self.assumptions,
            "evidence_quality": round(self.evidence_quality, 4),
            "charge_breakdown": self.charge_breakdown,
        }


@dataclass
class PredictionComputation:
    """Full, reproducible output of one prediction run."""

    target: str
    issue_price: Decimal
    lot_size: int | None
    base_gain_pct: float
    base_listing_price: Decimal
    scenarios: dict[str, ScenarioResult]
    interval_lower_gain_pct: float | None
    interval_upper_gain_pct: float | None
    interval_nominal_coverage: float
    interval_method: str
    interval_calibration_n: int
    overall_score: float | None
    evidence_completeness: float
    formula_trace: list[dict[str, Any]] = field(default_factory=list)
    assumptions: dict[str, Any] = field(default_factory=dict)
    factor_breakdown: list[dict[str, Any]] = field(default_factory=list)
    supporting_factors: list[dict[str, Any]] = field(default_factory=list)
    opposing_factors: list[dict[str, Any]] = field(default_factory=list)
    missing_information: list[str] = field(default_factory=list)
    gmp_used: bool = False
    gmp_contribution_pct_points: float | None = None
    gmp_reference: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "issue_price": str(self.issue_price),
            "lot_size": self.lot_size,
            "base_gain_pct": round(self.base_gain_pct, 4),
            "base_listing_price": str(self.base_listing_price),
            "scenarios": {k: v.as_dict() for k, v in self.scenarios.items()},
            "interval": {
                "lower_gain_pct": None
                if self.interval_lower_gain_pct is None
                else round(self.interval_lower_gain_pct, 4),
                "upper_gain_pct": None
                if self.interval_upper_gain_pct is None
                else round(self.interval_upper_gain_pct, 4),
                "nominal_coverage": self.interval_nominal_coverage,
                "method": self.interval_method,
                "calibration_observations": self.interval_calibration_n,
            },
            "overall_score": self.overall_score,
            "evidence_completeness": round(self.evidence_completeness, 4),
            "formula_trace": self.formula_trace,
            "assumptions": self.assumptions,
            "factor_breakdown": self.factor_breakdown,
            "supporting_factors": self.supporting_factors,
            "opposing_factors": self.opposing_factors,
            "missing_information": self.missing_information,
            "gmp": {
                "used_in_prediction": self.gmp_used,
                "contribution_pct_points": self.gmp_contribution_pct_points,
                "reference": self.gmp_reference,
            },
        }


def _profit_per_lot(
    issue_price: Decimal,
    listing_price: Decimal,
    lot_size: int | None,
    schedule: ChargeSchedule,
) -> tuple[Decimal | None, Decimal | None, dict[str, Any] | None]:
    if not lot_size:
        return None, None, None
    breakdown = compute_charges(
        buy_price=issue_price, sell_price=listing_price, quantity=lot_size, schedule=schedule
    )
    return breakdown.gross_profit, breakdown.net_profit, breakdown.as_dict()


def _scenario(
    name: str,
    gain_pct: float,
    issue_price: Decimal,
    lot_size: int | None,
    schedule: ChargeSchedule,
    basis: str,
    supporting: list[dict[str, Any]],
    opposing: list[dict[str, Any]],
    assumptions: list[str],
    evidence_quality: float,
) -> ScenarioResult:
    price = price_from_gain(gain_pct, issue_price)
    gross, net, breakdown = _profit_per_lot(issue_price, price, lot_size, schedule)
    return ScenarioResult(
        name=name,
        gain_pct=gain_pct,
        listing_price=price,
        gain_per_share_inr=gain_per_share(price, issue_price),
        gross_profit_per_lot_inr=gross,
        net_profit_per_lot_inr=net,
        basis=basis,
        supporting_factors=supporting,
        opposing_factors=opposing,
        assumptions=assumptions,
        evidence_quality=evidence_quality,
        charge_breakdown=breakdown,
    )


def compute_prediction(
    *,
    target: str,
    issue_price: Decimal,
    lot_size: int | None,
    bundle: AnalysisBundle,
    scoring: ScoringResult,
    calibration: Calibration,
    charge_schedule: ChargeSchedule | None = None,
    gmp_calibration: Calibration | None = None,
) -> PredictionComputation:
    """Turn evidence into a listing-gain estimate using only calibrated relationships.

    The point estimate comes from the historical calibration, never from a hand-picked
    percentage. Scenarios and the interval come from the calibration's out-of-sample
    residual quantiles, so their width reflects measured error, not model confidence.
    """
    if not calibration.available:
        raise ValueError("compute_prediction requires an available calibration")

    schedule = charge_schedule or ChargeSchedule()
    score = scoring.overall_score
    trace: list[dict[str, Any]] = []
    assumptions: dict[str, Any] = {
        "calibration": calibration.as_dict(),
        "charge_schedule": schedule.as_dict(),
        "issue_price_basis": "fixed issue price"
        if bundle.metric("valuation", "post_issue_pe") is not None
        else "effective price used for arithmetic",
    }

    base_gain = calibration.predict(score)
    if base_gain is None:
        raise ValueError("Calibration produced no point estimate")

    if calibration.mode == "score_regression":
        trace.append(
            {
                "step": "base_gain_pct",
                "expression": "intercept + slope * composite_score",
                "values": {
                    "intercept": calibration.intercept,
                    "slope": calibration.slope,
                    "composite_score": score,
                    "r_squared": calibration.r_squared,
                    "calibration_observations": calibration.n_observations,
                },
                "result": base_gain,
            }
        )
    elif calibration.mode == "ml_model":
        trace.append(
            {
                "step": "base_gain_pct",
                "expression": f"promoted model {calibration.model_label} applied to the "
                "pre-listing feature vector",
                "values": {
                    "model": calibration.model_label,
                    "backtest_observations": calibration.n_observations,
                },
                "result": base_gain,
            }
        )
    else:
        trace.append(
            {
                "step": "base_gain_pct",
                "expression": "mean(actual listing gain over verified history)",
                "values": {
                    "historical_mean": calibration.historical_mean,
                    "calibration_observations": calibration.n_observations,
                    "reason": "; ".join(calibration.notes) or "score slope not yet trusted",
                },
                "result": base_gain,
            }
        )

    gmp_contribution = None
    gmp_used = False
    gmp_pct = bundle.metric("gmp", "gmp_latest_pct")
    if (
        gmp_calibration is not None
        and gmp_calibration.available
        and gmp_calibration.improves_on_baseline
        and gmp_pct is not None
    ):
        gmp_point = gmp_calibration.predict(score, gmp_pct)
        if gmp_point is not None:
            gmp_point = calibration.clip_to_history(gmp_point)
            gmp_contribution = gmp_point - base_gain
            gmp_used = True
            base_gain = gmp_point
            trace.append(
                {
                    "step": "gmp_overlay",
                    "expression": "intercept + score_coefficient * composite_score "
                    "+ gmp_coefficient * gmp_latest_pct",
                    "values": {
                        "intercept": gmp_calibration.intercept,
                        "score_coefficient": gmp_calibration.score_coefficient,
                        "gmp_coefficient": gmp_calibration.gmp_coefficient,
                        "composite_score": score,
                        "gmp_latest_pct": gmp_pct,
                        "contribution_pct_points": gmp_contribution,
                        "loo_mae": gmp_calibration.loo_mae,
                        "baseline_loo_mae": gmp_calibration.baseline_loo_mae,
                        "calibration_observations": gmp_calibration.n_observations,
                    },
                    "result": base_gain,
                }
            )
            assumptions["gmp_overlay"] = (
                "The grey market premium overlay is applied only because it beat the "
                "score-only baseline on out-of-sample error. GMP remains unofficial and "
                "unverifiable data."
            )
    elif gmp_pct is not None:
        assumptions["gmp_overlay"] = (
            "A grey market premium reading exists but was not used: either no validated "
            "GMP calibration is available, or it did not beat the score-only baseline out "
            "of sample."
        )

    base_price = price_from_gain(base_gain, issue_price)
    trace.append(
        {
            "step": "base_listing_price",
            "expression": "issue_price * (1 + base_gain_pct / 100)",
            "values": {"issue_price": str(issue_price), "base_gain_pct": base_gain},
            "result": str(base_price),
        }
    )

    bear_gain, bull_gain = calibration.scenarios(base_gain)
    lower, upper = calibration.interval(base_gain)

    if bear_gain is None or bull_gain is None:
        bear_gain = base_gain - (calibration.historical_sd or 0.0)
        bull_gain = base_gain + (calibration.historical_sd or 0.0)
        assumptions["scenario_fallback"] = (
            "Residual quantiles were unavailable, so scenarios fall back to one historical "
            "standard deviation around the point estimate."
        )

    supporting = [f.as_dict() for f in bundle.supporting]
    opposing = [f.as_dict() for f in bundle.opposing]
    evidence_quality = bundle.evidence_completeness * scoring.confidence_multiplier

    scenarios = {
        str(Scenario.BEARISH): _scenario(
            str(Scenario.BEARISH),
            bear_gain,
            issue_price,
            lot_size,
            schedule,
            basis=f"Point estimate plus the {SCEN_LOW_LABEL} residual quantile measured over "
            f"{calibration.n_observations} verified outcomes.",
            supporting=supporting,
            opposing=opposing,
            assumptions=[
                "Assumes the issue lists into conditions at the weak end of the historical "
                "error distribution for comparable evidence.",
                *calibration.notes,
            ],
            evidence_quality=evidence_quality,
        ),
        str(Scenario.BASE): _scenario(
            str(Scenario.BASE),
            base_gain,
            issue_price,
            lot_size,
            schedule,
            basis="Calibrated point estimate from verified historical outcomes.",
            supporting=supporting,
            opposing=opposing,
            assumptions=[
                "Assumes the historical relationship between the evidence score and listing "
                "outcomes continues to hold.",
                *calibration.notes,
            ],
            evidence_quality=evidence_quality,
        ),
        str(Scenario.BULLISH): _scenario(
            str(Scenario.BULLISH),
            bull_gain,
            issue_price,
            lot_size,
            schedule,
            basis=f"Point estimate plus the {SCEN_HIGH_LABEL} residual quantile measured over "
            f"{calibration.n_observations} verified outcomes.",
            supporting=supporting,
            opposing=opposing,
            assumptions=[
                "Assumes the issue lists into conditions at the strong end of the historical "
                "error distribution for comparable evidence.",
                *calibration.notes,
            ],
            evidence_quality=evidence_quality,
        ),
    }

    assumptions["interval_interpretation"] = (
        f"The interval is the {calibration.interval_coverage:.0%} empirical range of "
        "out-of-sample errors on verified history. It describes where the listing gain has "
        "historically fallen for comparable evidence. It is not the probability of making a "
        "profit."
    )

    return PredictionComputation(
        target=target,
        issue_price=issue_price,
        lot_size=lot_size,
        base_gain_pct=base_gain,
        base_listing_price=base_price,
        scenarios=scenarios,
        interval_lower_gain_pct=lower,
        interval_upper_gain_pct=upper,
        interval_nominal_coverage=calibration.interval_coverage,
        interval_method="leave-one-out residual quantiles on verified outcomes",
        interval_calibration_n=calibration.n_observations,
        overall_score=score,
        evidence_completeness=bundle.evidence_completeness,
        formula_trace=trace,
        assumptions=assumptions,
        factor_breakdown=[f.as_dict() for f in scoring.factors],
        supporting_factors=supporting,
        opposing_factors=opposing,
        missing_information=sorted(set(bundle.missing_critical + bundle.missing_all)),
        gmp_used=gmp_used,
        gmp_contribution_pct_points=gmp_contribution,
        gmp_reference=(bundle.blocks["gmp"].as_dict() if "gmp" in bundle.blocks else None),
    )
