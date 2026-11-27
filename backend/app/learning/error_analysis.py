from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import ML_MODEL_KINDS, PredictionTarget, Scenario
from app.core.logging import get_logger
from app.models import (
    Ipo,
    IpoActualResult,
    IpoMarketData,
    IpoPrediction,
    IpoPredictionError,
    ModelVersion,
)

log = get_logger(__name__)

#: Absolute error, in percentage points, above which a miss is worth attributing.
MATERIAL_ERROR_PP = 8.0
QIB_STRONG = 10.0
PEER_PREMIUM_HIGH_PCT = 20.0
WEAK_CASH_CONVERSION = 0.6


def _snapshot_metric(prediction: IpoPrediction, block: str, key: str) -> float | None:
    payload = (prediction.snapshot.payload or {}) if prediction.snapshot else {}
    metrics = ((payload.get("analysis") or {}).get("blocks") or {}).get(block, {}).get("metrics", {})
    entry = metrics.get(key)
    return entry.get("value") if isinstance(entry, dict) else None


def _market_move_after_prediction(
    session: Session, prediction: IpoPrediction, actual: IpoActualResult
) -> float | None:
    """Nifty move between the prediction date and the listing date.

    Looking after the prediction timestamp is correct here: this is post-hoc error
    attribution, not a feature. It is never written back into a snapshot.
    """
    if actual.listing_date is None:
        return None
    rows = session.scalars(
        select(IpoMarketData)
        .where(IpoMarketData.ipo_id == prediction.ipo_id)
        .order_by(IpoMarketData.as_of_date.asc())
    ).all()
    if len(rows) < 2:
        return None
    pred_date = prediction.prediction_timestamp.date()
    before = [r for r in rows if r.as_of_date <= pred_date and r.nifty50_close]
    after = [r for r in rows if r.as_of_date >= actual.listing_date and r.nifty50_close]
    if not before or not after:
        return None
    start = float(before[-1].nifty50_close)
    end = float(after[0].nifty50_close)
    if start <= 0:
        return None
    return (end / start - 1.0) * 100.0


def attribute(
    session: Session,
    prediction: IpoPrediction,
    actual: IpoActualResult,
    actual_gain: float,
) -> list[dict[str, Any]]:
    """Explain one miss with reason codes, each carrying the metric that triggered it."""
    if prediction.base_gain_pct is None:
        return [
            {
                "code": "no_numeric_prediction",
                "explanation": "The platform refused a numeric prediction, so there is no "
                "error to attribute.",
                "metric": None,
                "value": None,
            }
        ]

    error = actual_gain - prediction.base_gain_pct
    reasons: list[dict[str, Any]] = []

    def add(code: str, explanation: str, metric: str | None, value: float | None) -> None:
        reasons.append(
            {"code": code, "explanation": explanation, "metric": metric, "value": value}
        )

    if abs(error) < MATERIAL_ERROR_PP:
        add(
            "within_tolerance",
            f"Absolute error of {abs(error):.1f} percentage points is below the "
            f"{MATERIAL_ERROR_PP:.0f} point threshold for attribution.",
            "absolute_error",
            round(abs(error), 4),
        )
        return reasons

    over_predicted = error < 0
    qib = _snapshot_metric(prediction, "subscription", "qib_subscription_times")
    premium = _snapshot_metric(prediction, "valuation", "premium_to_peer_pe_pct")
    ocf = _snapshot_metric(prediction, "financials", "ocf_to_pat")
    vix = _snapshot_metric(prediction, "market", "india_vix")

    if over_predicted and qib is not None and qib >= QIB_STRONG:
        add(
            "overestimated_institutional_demand",
            f"The issue was predicted high on a QIB book of {qib:.1f}x, but listed "
            f"{abs(error):.1f} points below the estimate.",
            "qib_subscription_times",
            qib,
        )

    if over_predicted and premium is not None and premium > PEER_PREMIUM_HIGH_PCT:
        add(
            "overvalued_company",
            f"The issue was priced {premium:.1f}% above the peer median P/E, which the "
            "model did not discount enough.",
            "premium_to_peer_pe_pct",
            premium,
        )

    if over_predicted and ocf is not None and ocf < WEAK_CASH_CONVERSION:
        add(
            "poor_financial_fundamentals",
            f"Operating cash flow was only {ocf:.2f}x PAT, and the weak cash conversion "
            "was under-weighted.",
            "ocf_to_pat",
            ocf,
        )

    move = _market_move_after_prediction(session, prediction, actual)
    if move is not None and move <= -3.0 and over_predicted:
        add(
            "unexpected_market_correction",
            f"The Nifty 50 fell {abs(move):.1f}% between the prediction and the listing.",
            "nifty_move_prediction_to_listing_pct",
            round(move, 4),
        )
    elif move is not None and move >= 3.0 and not over_predicted:
        add(
            "market_rallied_after_prediction",
            f"The Nifty 50 rose {move:.1f}% between the prediction and the listing.",
            "nifty_move_prediction_to_listing_pct",
            round(move, 4),
        )

    if prediction.gmp_used:
        add(
            "unreliable_gmp_signal",
            "The grey market premium overlay was applied to this prediction and the "
            f"outcome missed by {abs(error):.1f} points.",
            "gmp_contribution_pct_points",
            prediction.gmp_contribution_pct_points,
        )

    if prediction.evidence_completeness is not None and prediction.evidence_completeness < 0.7:
        add(
            "thin_evidence_base",
            f"Only {prediction.evidence_completeness:.0%} of the weighted evidence was "
            "available at prediction time.",
            "evidence_completeness",
            round(prediction.evidence_completeness, 4),
        )

    model = session.get(ModelVersion, prediction.model_version_id)
    if (
        model is not None
        and str(model.kind) in ML_MODEL_KINDS
        and prediction.evidence_completeness is not None
        and prediction.evidence_completeness >= 0.8
    ):
        add(
            "possible_model_overfitting",
            f"Model {model.label} missed by {abs(error):.1f} points despite near-complete "
            "evidence, which is a candidate overfitting signal for the next evaluation.",
            "absolute_error",
            round(abs(error), 4),
        )

    if vix is not None and vix >= 20.0 and abs(error) >= MATERIAL_ERROR_PP:
        add(
            "high_volatility_regime",
            f"India VIX was {vix:.1f} at prediction time, a regime in which listing-day "
            "outcomes disperse more widely.",
            "india_vix",
            vix,
        )

    if not reasons:
        add(
            "unexplained",
            f"Error of {error:+.1f} points is material but no configured attribution rule "
            "matched. This case is worth a manual review.",
            "error_pct_points",
            round(error, 4),
        )
    return reasons


def _closest_scenario(prediction: IpoPrediction, actual_gain: float) -> str | None:
    options = {
        str(Scenario.BEARISH): prediction.bearish_gain_pct,
        str(Scenario.BASE): prediction.base_gain_pct,
        str(Scenario.BULLISH): prediction.bullish_gain_pct,
    }
    present = {k: v for k, v in options.items() if v is not None}
    if not present:
        return None
    return min(present, key=lambda k: abs(present[k] - actual_gain))


def evaluate_prediction(
    session: Session, prediction: IpoPrediction, actual: IpoActualResult
) -> IpoPredictionError | None:
    """Create the error row for one prediction against one verified outcome.

    Returns None when there is nothing comparable: a refusal, an unverified outcome, or
    a missing actual gain for the prediction's target.
    """
    if not actual.is_verified:
        return None
    if not prediction.is_numeric or prediction.base_gain_pct is None:
        return None

    actual_gain = (
        actual.actual_open_gain_pct
        if str(prediction.target) == str(PredictionTarget.LISTING_OPEN_GAIN)
        else actual.actual_close_gain_pct
    )
    if actual_gain is None:
        return None

    existing = session.scalars(
        select(IpoPredictionError).where(
            IpoPredictionError.prediction_id == prediction.id,
            IpoPredictionError.actual_result_id == actual.id,
        )
    ).first()
    if existing is not None:
        return existing

    error = actual_gain - prediction.base_gain_pct
    ipo = session.get(Ipo, prediction.ipo_id)
    payload = (prediction.snapshot.payload or {}) if prediction.snapshot else {}
    segments = ((payload.get("features") or {}).get("segments")) or {}

    covered = None
    if prediction.interval_lower_gain_pct is not None and prediction.interval_upper_gain_pct is not None:
        covered = bool(
            prediction.interval_lower_gain_pct <= actual_gain <= prediction.interval_upper_gain_pct
        )

    bracketed = None
    if prediction.bearish_gain_pct is not None and prediction.bullish_gain_pct is not None:
        bracketed = bool(prediction.bearish_gain_pct <= actual_gain <= prediction.bullish_gain_pct)

    row = IpoPredictionError(
        prediction_id=prediction.id,
        actual_result_id=actual.id,
        ipo_id=prediction.ipo_id,
        model_version_id=prediction.model_version_id,
        target=prediction.target,
        predicted_gain_pct=prediction.base_gain_pct,
        actual_gain_pct=actual_gain,
        error_pct_points=error,
        absolute_error=abs(error),
        squared_error=error**2,
        direction_correct=bool((actual_gain > 0) == (prediction.base_gain_pct > 0)),
        scenario_bracketed=bracketed,
        closest_scenario=_closest_scenario(prediction, actual_gain),
        interval_covered=covered,
        attribution=attribute(session, prediction, actual, actual_gain),
        segment_tags={
            "sector": (ipo.sector if ipo else None) or segments.get("sector") or "unknown",
            "subscription_band": segments.get("subscription_band", "unknown"),
            "issue_size_band": segments.get("issue_size_band", "unknown"),
            "market_regime": segments.get("market_regime", "unknown"),
        },
        analysed_at=dt.datetime.now(dt.timezone.utc),
    )
    session.add(row)
    session.flush()
    return row
