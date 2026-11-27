from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.enums import Exchange, SourceType, VerificationStatus


class SourceMeta(BaseModel):
    """Where a submitted value came from. Required on every ingest call."""

    source_type: SourceType
    source_name: str | None = None
    source_url: str | None = None
    document_page: int | None = None
    retrieved_at: dt.datetime | None = None
    published_at: dt.datetime | None = None
    verification_status: VerificationStatus = VerificationStatus.REPORTED
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    notes: str | None = None

    @field_validator("verification_status")
    @classmethod
    def _verified_needs_official_source(
        cls, value: VerificationStatus, info
    ) -> VerificationStatus:
        source_type = (info.data or {}).get("source_type")
        official = {
            SourceType.EXCHANGE_NSE,
            SourceType.EXCHANGE_BSE,
            SourceType.SEBI_FILING,
            SourceType.RHP,
            SourceType.COMPANY_FILING,
            SourceType.REGISTRAR,
        }
        if value == VerificationStatus.VERIFIED and source_type not in official:
            raise ValueError(
                "verification_status 'verified' requires an official source_type "
                "(exchange, SEBI filing, RHP, company filing or registrar)."
            )
        return value


class IpoIngestPayload(BaseModel):
    """A full or partial IPO record plus any child collections.

    Extra keys are allowed so an operator can post additional child collections
    without a schema change, but the `source` block is mandatory: nothing is stored
    without provenance.
    """

    model_config = ConfigDict(extra="allow")

    company_name: str
    source: SourceMeta
    slug: str | None = None
    open_date: dt.date | None = None
    close_date: dt.date | None = None
    listing_date: dt.date | None = None
    issue_price: Decimal | None = None
    price_band_lower: Decimal | None = None
    price_band_upper: Decimal | None = None
    lot_size: int | None = None
    exchange: Exchange | None = None
    reported_unit: str | None = Field(
        default=None,
        description="Unit the money fields are reported in: absolute, lakh, crore, million.",
    )
    is_mainboard: bool = True

    financials: list[dict[str, Any]] | None = None
    subscriptions: list[dict[str, Any]] | None = None
    peers: list[dict[str, Any]] | None = None
    market_data: list[dict[str, Any]] | None = None
    gmp_observations: list[dict[str, Any]] | None = None
    risk_factors: list[dict[str, Any]] | None = None

    def to_payload(self) -> dict[str, Any]:
        data = self.model_dump(exclude_none=True, mode="json")
        data["source"] = self.source.model_dump(exclude_none=True, mode="json")
        return data


class IngestResponse(BaseModel):
    adapter: str
    created: int
    updated: int
    skipped: int = 0
    records: list[dict[str, Any]] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)


class CsvIngestResponse(IngestResponse):
    kind: str
    rows_received: int


class DocumentExtractResponse(BaseModel):
    document_path: str
    document_checksum: str
    page_count: int
    detected_unit: str
    fiscal_years: list[str]
    pages_scanned: list[int]
    candidates: list[dict[str, Any]]
    risk_headings: list[dict[str, Any]]
    warnings: list[str]
    requires_confirmation: bool = True
    note: str


class AcceptedCandidate(BaseModel):
    field: str
    fiscal_year: str
    value: Decimal
    reported_unit: str = "absolute"
    page: int | None = None


class DocumentConfirmRequest(BaseModel):
    ipo_id: int
    document_checksum: str
    accepted: list[AcceptedCandidate]
    source_url: str | None = None
    source_name: str | None = None
    is_drhp: bool = False
    risk_factors: list[dict[str, Any]] | None = None


class ActualResultRequest(BaseModel):
    """A listing-day outcome. Only an official exchange source may be verified."""

    exchange: Exchange = Exchange.NSE
    listing_date: dt.date
    open_price: Decimal | None = None
    day_high: Decimal | None = None
    day_low: Decimal | None = None
    close_price: Decimal | None = None
    volume: int | None = None
    turnover_inr: Decimal | None = None
    source: SourceMeta
    verified: bool = False
    notes: str | None = None

    @field_validator("verified")
    @classmethod
    def _only_exchange_verified(cls, value: bool, info) -> bool:
        if not value:
            return value
        source = (info.data or {}).get("source")
        allowed = {SourceType.EXCHANGE_NSE, SourceType.EXCHANGE_BSE}
        if source is None or source.source_type not in allowed:
            raise ValueError(
                "A listing outcome may be marked verified only when its source_type is "
                "exchange_nse or exchange_bse."
            )
        return value
