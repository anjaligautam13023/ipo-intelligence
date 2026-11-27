from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import IpoStatus


class IpoSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    company_name: str
    symbol: str | None = None
    sector: str | None = None
    exchange: str
    status: str
    open_date: dt.date | None = None
    close_date: dt.date | None = None
    listing_date: dt.date | None = None
    price_band_lower: Decimal | None = None
    price_band_upper: Decimal | None = None
    issue_price: Decimal | None = None
    lot_size: int | None = None
    total_issue_size_inr: Decimal | None = None


class PredictionTeaser(BaseModel):
    target: str
    is_numeric: bool
    base_gain_pct: float | None = None
    bearish_gain_pct: float | None = None
    bullish_gain_pct: float | None = None
    interval_lower_gain_pct: float | None = None
    interval_upper_gain_pct: float | None = None
    evidence_completeness: float | None = None
    refusal_reason: str | None = None
    model_version: str | None = None
    prediction_timestamp: dt.datetime | None = None


class ActualResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exchange: str
    listing_date: dt.date | None = None
    listing_open_price: Decimal | None = None
    listing_close_price: Decimal | None = None
    actual_open_gain_pct: float | None = None
    actual_close_gain_pct: float | None = None
    is_verified: bool
    verified_at: dt.datetime | None = None


class IpoListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[IpoSummary]
    status_counts: dict[str, int] = Field(default_factory=dict)


class IpoDetail(IpoSummary):
    isin: str | None = None
    industry: str | None = None
    allotment_date: dt.date | None = None
    refund_date: dt.date | None = None
    face_value: Decimal | None = None
    fresh_issue_inr: Decimal | None = None
    ofs_inr: Decimal | None = None
    anchor_portion_inr: Decimal | None = None
    total_shares_offered: int | None = None
    shares_outstanding_post_issue: int | None = None
    pre_issue_market_cap_inr: Decimal | None = None
    post_issue_market_cap_inr: Decimal | None = None
    promoter_holding_pre_pct: float | None = None
    promoter_holding_post_pct: float | None = None
    lead_managers: list[Any] | None = None
    registrar: str | None = None
    objects_of_issue: list[Any] | None = None
    rhp_url: str | None = None
    drhp_url: str | None = None
    notes: str | None = None
    is_mainboard: bool = True

    predictions: list[PredictionTeaser] = Field(default_factory=list)
    actual_results: list[ActualResultOut] = Field(default_factory=list)
    source_count: int = 0


class IpoFilters(BaseModel):
    status: IpoStatus | None = None
    sector: str | None = None
    listing_from: dt.date | None = None
    listing_to: dt.date | None = None
    min_issue_size_inr: Decimal | None = None
    max_issue_size_inr: Decimal | None = None
    min_expected_gain_pct: float | None = None
    max_expected_gain_pct: float | None = None
    search: str | None = None
