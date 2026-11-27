from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import PredictionTarget


class ChargeOverrides(BaseModel):
    """Optional overrides for the cost assumptions in the net-profit figure."""

    brokerage_per_order_inr: Decimal | None = None
    brokerage_pct_of_turnover: Decimal | None = None
    stt_sell_pct: Decimal | None = None
    stamp_duty_buy_pct: Decimal | None = None
    dp_charge_per_sell_inr: Decimal | None = None
    stcg_pct: Decimal | None = None
    apply_capital_gains_tax: bool | None = None


class PredictionRequest(BaseModel):
    target: PredictionTarget = PredictionTarget.LISTING_OPEN_GAIN
    as_of: dt.datetime | None = Field(
        default=None,
        description="Prediction timestamp. Inputs dated after it are excluded. Defaults to now.",
    )
    charge_overrides: ChargeOverrides | None = None


class PredictionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ipo_id: int
    target: str
    prediction_timestamp: dt.datetime
    is_numeric: bool
    refusal_reason: str | None = None
    issue_price_used: Decimal | None = None
    lot_size_used: int | None = None
    base_listing_price: Decimal | None = None
    base_gain_pct: float | None = None
    bearish_listing_price: Decimal | None = None
    bearish_gain_pct: float | None = None
    bullish_listing_price: Decimal | None = None
    bullish_gain_pct: float | None = None
    interval_lower_gain_pct: float | None = None
    interval_upper_gain_pct: float | None = None
    interval_nominal_coverage: float | None = None
    interval_method: str | None = None
    interval_calibration_n: int | None = None
    gain_per_share_inr: Decimal | None = None
    gross_profit_per_lot_inr: Decimal | None = None
    net_profit_per_lot_inr: Decimal | None = None
    overall_score: float | None = None
    evidence_completeness: float | None = None
    gmp_used: bool = False
    gmp_contribution_pct_points: float | None = None
    superseded_by_id: int | None = None


class PredictionDetail(PredictionSummary):
    model_version: str | None = None
    model_kind: str | None = None
    snapshot_id: int | None = None
    factor_breakdown: list[dict[str, Any]] | None = None
    formula_trace: list[dict[str, Any]] | None = None
    supporting_factors: list[dict[str, Any]] | None = None
    opposing_factors: list[dict[str, Any]] | None = None
    missing_information: list[str] | None = None
    assumptions: dict[str, Any] | None = None
    charge_assumptions: dict[str, Any] | None = None


class PredictionResponse(BaseModel):
    produced: bool
    message: str | None = None
    refusal_reason: str | None = None
    prediction: PredictionDetail | None = None
    computation: dict[str, Any] | None = None
    evidence_completeness: float
    missing_critical: list[str] = Field(default_factory=list)
    calibration: dict[str, Any] = Field(default_factory=dict)
    analysis: dict[str, Any] | None = None
