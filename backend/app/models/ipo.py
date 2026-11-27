from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import (
    OFFICIAL_SOURCE_TYPES,
    Exchange,
    InvestorCategory,
    IpoStatus,
    RiskEvidenceKind,
    RiskSeverity,
    ValuationVerdict,
    VerificationStatus,
)
from app.models.base import Base, BigMoney, Money, Multiple, TimestampMixin


class Ipo(Base, TimestampMixin):
    """One Indian Mainboard IPO issue."""

    __tablename__ = "ipos"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_ipos_slug"),
        UniqueConstraint("company_name", "open_date", name="uq_ipos_company_open_date"),
        Index("ix_ipos_status_listing_date", "status", "listing_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(160), nullable=False)
    company_name: Mapped[str] = mapped_column(String(240), nullable=False)
    symbol: Mapped[str | None] = mapped_column(String(32))
    isin: Mapped[str | None] = mapped_column(String(16))
    sector: Mapped[str | None] = mapped_column(String(120))
    industry: Mapped[str | None] = mapped_column(String(120))
    exchange: Mapped[str] = mapped_column(String(16), default=Exchange.BOTH.value, nullable=False)
    is_mainboard: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    status: Mapped[str] = mapped_column(String(24), default=IpoStatus.UPCOMING.value, nullable=False)

    open_date: Mapped[dt.date | None] = mapped_column(Date)
    close_date: Mapped[dt.date | None] = mapped_column(Date)
    allotment_date: Mapped[dt.date | None] = mapped_column(Date)
    refund_date: Mapped[dt.date | None] = mapped_column(Date)
    listing_date: Mapped[dt.date | None] = mapped_column(Date)

    price_band_lower: Mapped[Decimal | None] = mapped_column(Money)
    price_band_upper: Mapped[Decimal | None] = mapped_column(Money)
    issue_price: Mapped[Decimal | None] = mapped_column(Money)
    face_value: Mapped[Decimal | None] = mapped_column(Money)
    lot_size: Mapped[int | None] = mapped_column(Integer)

    total_issue_size_inr: Mapped[Decimal | None] = mapped_column(BigMoney)
    fresh_issue_inr: Mapped[Decimal | None] = mapped_column(BigMoney)
    ofs_inr: Mapped[Decimal | None] = mapped_column(BigMoney)
    total_shares_offered: Mapped[int | None] = mapped_column(Integer)
    anchor_portion_inr: Mapped[Decimal | None] = mapped_column(BigMoney)

    shares_outstanding_post_issue: Mapped[int | None] = mapped_column(Integer)
    pre_issue_market_cap_inr: Mapped[Decimal | None] = mapped_column(BigMoney)
    post_issue_market_cap_inr: Mapped[Decimal | None] = mapped_column(BigMoney)

    promoter_holding_pre_pct: Mapped[float | None] = mapped_column(Float)
    promoter_holding_post_pct: Mapped[float | None] = mapped_column(Float)

    lead_managers: Mapped[list | None] = mapped_column(JSON)
    registrar: Mapped[str | None] = mapped_column(String(200))
    objects_of_issue: Mapped[list | None] = mapped_column(JSON)

    rhp_url: Mapped[str | None] = mapped_column(Text)
    drhp_url: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)

    financials: Mapped[list["IpoFinancial"]] = relationship(
        back_populates="ipo", cascade="all, delete-orphan", lazy="selectin"
    )
    subscriptions: Mapped[list["IpoSubscription"]] = relationship(
        back_populates="ipo", cascade="all, delete-orphan", lazy="selectin"
    )
    valuations: Mapped[list["IpoValuation"]] = relationship(
        back_populates="ipo", cascade="all, delete-orphan"
    )
    market_data: Mapped[list["IpoMarketData"]] = relationship(
        back_populates="ipo", cascade="all, delete-orphan"
    )
    risk_factors: Mapped[list["IpoRiskFactor"]] = relationship(
        back_populates="ipo", cascade="all, delete-orphan"
    )
    gmp_observations: Mapped[list["IpoGmpObservation"]] = relationship(
        back_populates="ipo", cascade="all, delete-orphan"
    )
    peers: Mapped[list["IpoPeerCompany"]] = relationship(
        back_populates="ipo", cascade="all, delete-orphan"
    )
    sources: Mapped[list["IpoSource"]] = relationship(
        back_populates="ipo", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Ipo {self.slug} status={self.status}>"


class IpoFinancial(Base, TimestampMixin):
    """One reported fiscal period for the issuer. All amounts stored in absolute INR."""

    __tablename__ = "ipo_financials"
    __table_args__ = (
        UniqueConstraint("ipo_id", "fiscal_year", "is_restated", name="uq_ipo_financials_period"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), index=True)

    fiscal_year: Mapped[str] = mapped_column(String(16), nullable=False)  # e.g. "FY2024"
    period_end: Mapped[dt.date | None] = mapped_column(Date)
    months_in_period: Mapped[int | None] = mapped_column(Integer)
    is_restated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_audited: Mapped[bool | None] = mapped_column(Boolean)
    reported_unit: Mapped[str | None] = mapped_column(String(24))  # audit trail: "lakh"/"crore"/"absolute"

    revenue: Mapped[Decimal | None] = mapped_column(BigMoney)
    other_income: Mapped[Decimal | None] = mapped_column(BigMoney)
    ebitda: Mapped[Decimal | None] = mapped_column(BigMoney)
    depreciation: Mapped[Decimal | None] = mapped_column(BigMoney)
    finance_cost: Mapped[Decimal | None] = mapped_column(BigMoney)
    pbt: Mapped[Decimal | None] = mapped_column(BigMoney)
    pat: Mapped[Decimal | None] = mapped_column(BigMoney)
    exceptional_items: Mapped[Decimal | None] = mapped_column(BigMoney)

    total_assets: Mapped[Decimal | None] = mapped_column(BigMoney)
    total_equity: Mapped[Decimal | None] = mapped_column(BigMoney)
    total_debt: Mapped[Decimal | None] = mapped_column(BigMoney)
    current_assets: Mapped[Decimal | None] = mapped_column(BigMoney)
    current_liabilities: Mapped[Decimal | None] = mapped_column(BigMoney)
    inventory: Mapped[Decimal | None] = mapped_column(BigMoney)
    cash_and_equivalents: Mapped[Decimal | None] = mapped_column(BigMoney)
    capital_employed: Mapped[Decimal | None] = mapped_column(BigMoney)
    ebit: Mapped[Decimal | None] = mapped_column(BigMoney)

    operating_cash_flow: Mapped[Decimal | None] = mapped_column(BigMoney)
    capex: Mapped[Decimal | None] = mapped_column(BigMoney)

    eps_basic: Mapped[Decimal | None] = mapped_column(Money)
    eps_diluted: Mapped[Decimal | None] = mapped_column(Money)

    contingent_liabilities: Mapped[Decimal | None] = mapped_column(BigMoney)
    related_party_txn_value: Mapped[Decimal | None] = mapped_column(BigMoney)
    top_customer_revenue_share_pct: Mapped[float | None] = mapped_column(Float)
    top5_customer_revenue_share_pct: Mapped[float | None] = mapped_column(Float)
    top_supplier_purchase_share_pct: Mapped[float | None] = mapped_column(Float)
    largest_segment_revenue_share_pct: Mapped[float | None] = mapped_column(Float)

    source_id: Mapped[int | None] = mapped_column(ForeignKey("ipo_sources.id", ondelete="SET NULL"))

    ipo: Mapped[Ipo] = relationship(back_populates="financials")


class IpoSubscription(Base, TimestampMixin):
    """A point-in-time subscription reading for one investor category."""

    __tablename__ = "ipo_subscriptions"
    __table_args__ = (
        UniqueConstraint("ipo_id", "category", "observed_at", name="uq_ipo_subscriptions_obs"),
        Index("ix_ipo_subscriptions_ipo_cat", "ipo_id", "category"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), index=True)

    category: Mapped[str] = mapped_column(String(16), nullable=False)
    observed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    day_index: Mapped[int | None] = mapped_column(Integer)  # 1-based bidding day
    is_final: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    subscription_times: Mapped[float | None] = mapped_column(Float)
    shares_offered: Mapped[int | None] = mapped_column(Integer)
    shares_bid_for: Mapped[int | None] = mapped_column(Integer)
    bid_amount_inr: Mapped[Decimal | None] = mapped_column(BigMoney)

    source_id: Mapped[int | None] = mapped_column(ForeignKey("ipo_sources.id", ondelete="SET NULL"))

    ipo: Mapped[Ipo] = relationship(back_populates="subscriptions")

    @property
    def category_enum(self) -> InvestorCategory:
        return InvestorCategory(self.category)


class IpoValuation(Base, TimestampMixin):
    """A computed valuation snapshot. Never overwritten; a new row per computation."""

    __tablename__ = "ipo_valuations"
    __table_args__ = (Index("ix_ipo_valuations_ipo_computed", "ipo_id", "computed_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), index=True)
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    basis_fiscal_year: Mapped[str | None] = mapped_column(String(16))
    eps_post_issue: Mapped[Decimal | None] = mapped_column(Money)
    book_value_per_share_post_issue: Mapped[Decimal | None] = mapped_column(Money)

    pre_issue_market_cap_inr: Mapped[Decimal | None] = mapped_column(BigMoney)
    post_issue_market_cap_inr: Mapped[Decimal | None] = mapped_column(BigMoney)
    enterprise_value_inr: Mapped[Decimal | None] = mapped_column(BigMoney)

    post_issue_pe: Mapped[Decimal | None] = mapped_column(Multiple)
    pre_issue_pe: Mapped[Decimal | None] = mapped_column(Multiple)
    price_to_book: Mapped[Decimal | None] = mapped_column(Multiple)
    ev_to_ebitda: Mapped[Decimal | None] = mapped_column(Multiple)

    peer_median_pe: Mapped[Decimal | None] = mapped_column(Multiple)
    peer_median_pb: Mapped[Decimal | None] = mapped_column(Multiple)
    peer_median_ev_ebitda: Mapped[Decimal | None] = mapped_column(Multiple)
    peer_count_used: Mapped[int | None] = mapped_column(Integer)

    premium_to_peer_pe_pct: Mapped[float | None] = mapped_column(Float)
    premium_to_peer_pb_pct: Mapped[float | None] = mapped_column(Float)

    implied_fair_price_low: Mapped[Decimal | None] = mapped_column(Money)
    implied_fair_price_mid: Mapped[Decimal | None] = mapped_column(Money)
    implied_fair_price_high: Mapped[Decimal | None] = mapped_column(Money)

    verdict: Mapped[str] = mapped_column(
        String(24), default=ValuationVerdict.UNDETERMINED.value, nullable=False
    )
    evidence_quality: Mapped[float | None] = mapped_column(Float)
    assumptions: Mapped[dict | None] = mapped_column(JSON)
    formula_trace: Mapped[list | None] = mapped_column(JSON)
    missing_inputs: Mapped[list | None] = mapped_column(JSON)

    ipo: Mapped[Ipo] = relationship(back_populates="valuations")


class IpoMarketData(Base, TimestampMixin):
    """Market conditions as of a date. Rows are append-only; one per (ipo, as_of_date)."""

    __tablename__ = "ipo_market_data"
    __table_args__ = (UniqueConstraint("ipo_id", "as_of_date", name="uq_ipo_market_data_asof"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), index=True)
    as_of_date: Mapped[dt.date] = mapped_column(Date, nullable=False)

    nifty50_close: Mapped[Decimal | None] = mapped_column(Money)
    nifty50_return_1m_pct: Mapped[float | None] = mapped_column(Float)
    nifty50_return_3m_pct: Mapped[float | None] = mapped_column(Float)
    sensex_close: Mapped[Decimal | None] = mapped_column(Money)
    sensex_return_1m_pct: Mapped[float | None] = mapped_column(Float)

    sector_index_name: Mapped[str | None] = mapped_column(String(80))
    sector_index_close: Mapped[Decimal | None] = mapped_column(Money)
    sector_index_return_1m_pct: Mapped[float | None] = mapped_column(Float)

    india_vix: Mapped[float | None] = mapped_column(Float)
    nifty_drawdown_from_52w_high_pct: Mapped[float | None] = mapped_column(Float)
    realized_volatility_20d_pct: Mapped[float | None] = mapped_column(Float)

    #: Mean listing-day gain of mainboard IPOs that listed in the trailing window
    #: strictly BEFORE as_of_date. Computed by the platform, never scraped.
    trailing_ipo_avg_listing_gain_pct: Mapped[float | None] = mapped_column(Float)
    trailing_ipo_window_days: Mapped[int | None] = mapped_column(Integer)
    trailing_ipo_sample_size: Mapped[int | None] = mapped_column(Integer)

    source_id: Mapped[int | None] = mapped_column(ForeignKey("ipo_sources.id", ondelete="SET NULL"))

    ipo: Mapped[Ipo] = relationship(back_populates="market_data")


class IpoRiskFactor(Base, TimestampMixin):
    __tablename__ = "ipo_risk_factors"
    __table_args__ = (
        UniqueConstraint("ipo_id", "category", "title", name="uq_ipo_risk_factors_title"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), index=True)

    category: Mapped[str] = mapped_column(String(48), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(12), default=RiskSeverity.MEDIUM.value, nullable=False)
    evidence_kind: Mapped[str] = mapped_column(
        String(16), default=RiskEvidenceKind.ANALYTICAL_OBSERVATION.value, nullable=False
    )
    metric_name: Mapped[str | None] = mapped_column(String(80))
    metric_value: Mapped[float | None] = mapped_column(Float)
    detected_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    source_id: Mapped[int | None] = mapped_column(ForeignKey("ipo_sources.id", ondelete="SET NULL"))

    ipo: Mapped[Ipo] = relationship(back_populates="risk_factors")


class IpoSource(Base, TimestampMixin):
    """Field-level provenance. Every stored value of consequence points here."""

    __tablename__ = "ipo_sources"
    __table_args__ = (
        Index("ix_ipo_sources_field", "ipo_id", "field_path"),
        Index("ix_ipo_sources_entity", "entity_table", "entity_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ipo_id: Mapped[int | None] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), index=True)

    field_path: Mapped[str] = mapped_column(String(160), nullable=False)
    entity_table: Mapped[str | None] = mapped_column(String(64))
    entity_id: Mapped[int | None] = mapped_column(Integer)

    value_text: Mapped[str | None] = mapped_column(Text)
    value_numeric: Mapped[Decimal | None] = mapped_column(BigMoney)

    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_name: Mapped[str | None] = mapped_column(String(160))
    source_url: Mapped[str | None] = mapped_column(Text)
    document_page: Mapped[int | None] = mapped_column(Integer)
    document_checksum: Mapped[str | None] = mapped_column(String(64))

    retrieved_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    verification_status: Mapped[str] = mapped_column(
        String(16), default=VerificationStatus.REPORTED.value, nullable=False
    )
    #: 0..1 quality indicator = trust tier of the source type, adjusted by the adapter.
    confidence: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)

    ipo: Mapped[Ipo | None] = relationship(back_populates="sources")

    @property
    def is_official(self) -> bool:
        return self.source_type in OFFICIAL_SOURCE_TYPES


class IpoGmpObservation(Base, TimestampMixin):
    """Grey-market premium reading. Unofficial by definition; flag is not settable to False."""

    __tablename__ = "ipo_gmp_observations"
    __table_args__ = (
        UniqueConstraint("ipo_id", "observed_at", "source_name", name="uq_ipo_gmp_obs"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), index=True)
    observed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    gmp_inr: Mapped[Decimal | None] = mapped_column(Money)
    gmp_pct_of_issue_price: Mapped[float | None] = mapped_column(Float)
    kostak_inr: Mapped[Decimal | None] = mapped_column(Money)
    subject_to_sauda_inr: Mapped[Decimal | None] = mapped_column(Money)

    source_name: Mapped[str | None] = mapped_column(String(160))
    source_url: Mapped[str | None] = mapped_column(Text)
    #: Always True. Present so queries and serialisers cannot forget the caveat.
    is_unofficial: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    ipo: Mapped[Ipo] = relationship(back_populates="gmp_observations")


class IpoPeerCompany(Base, TimestampMixin):
    """A listed comparable. `included` gates it out of peer medians when not defensible."""

    __tablename__ = "ipo_peer_companies"
    __table_args__ = (UniqueConstraint("ipo_id", "name", name="uq_ipo_peer_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), index=True)

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    ticker: Mapped[str | None] = mapped_column(String(32))
    as_of_date: Mapped[dt.date | None] = mapped_column(Date)

    pe: Mapped[Decimal | None] = mapped_column(Multiple)
    price_to_book: Mapped[Decimal | None] = mapped_column(Multiple)
    ev_to_ebitda: Mapped[Decimal | None] = mapped_column(Multiple)
    revenue_inr: Mapped[Decimal | None] = mapped_column(BigMoney)
    pat_inr: Mapped[Decimal | None] = mapped_column(BigMoney)
    market_cap_inr: Mapped[Decimal | None] = mapped_column(BigMoney)
    ebitda_margin_pct: Mapped[float | None] = mapped_column(Float)
    roe_pct: Mapped[float | None] = mapped_column(Float)

    comparability_rationale: Mapped[str | None] = mapped_column(Text)
    #: 0..1. Peers below `MIN_COMPARABILITY` are excluded from medians.
    comparability_score: Mapped[float | None] = mapped_column(Float)
    included: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    exclusion_reason: Mapped[str | None] = mapped_column(Text)

    source_id: Mapped[int | None] = mapped_column(ForeignKey("ipo_sources.id", ondelete="SET NULL"))

    ipo: Mapped[Ipo] = relationship(back_populates="peers")
