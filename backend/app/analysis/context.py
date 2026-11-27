from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.common import to_float
from app.core.enums import InvestorCategory
from app.models import (
    Ipo,
    IpoFinancial,
    IpoGmpObservation,
    IpoMarketData,
    IpoPeerCompany,
    IpoRiskFactor,
    IpoSubscription,
)


def _aware(value: dt.datetime | None) -> dt.datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


@dataclass(frozen=True)
class FinancialPeriod:
    fiscal_year: str
    period_end: dt.date | None
    months_in_period: int | None
    is_audited: bool | None
    revenue: float | None
    other_income: float | None
    ebitda: float | None
    depreciation: float | None
    finance_cost: float | None
    ebit: float | None
    pbt: float | None
    pat: float | None
    exceptional_items: float | None
    total_assets: float | None
    total_equity: float | None
    total_debt: float | None
    current_assets: float | None
    current_liabilities: float | None
    cash_and_equivalents: float | None
    capital_employed: float | None
    operating_cash_flow: float | None
    capex: float | None
    eps_basic: float | None
    eps_diluted: float | None
    contingent_liabilities: float | None
    related_party_txn_value: float | None
    top_customer_revenue_share_pct: float | None
    top5_customer_revenue_share_pct: float | None
    top_supplier_purchase_share_pct: float | None
    largest_segment_revenue_share_pct: float | None
    source_id: int | None

    @staticmethod
    def from_orm(row: IpoFinancial) -> "FinancialPeriod":
        f = to_float
        return FinancialPeriod(
            fiscal_year=row.fiscal_year,
            period_end=row.period_end,
            months_in_period=row.months_in_period,
            is_audited=row.is_audited,
            revenue=f(row.revenue),
            other_income=f(row.other_income),
            ebitda=f(row.ebitda),
            depreciation=f(row.depreciation),
            finance_cost=f(row.finance_cost),
            ebit=f(row.ebit),
            pbt=f(row.pbt),
            pat=f(row.pat),
            exceptional_items=f(row.exceptional_items),
            total_assets=f(row.total_assets),
            total_equity=f(row.total_equity),
            total_debt=f(row.total_debt),
            current_assets=f(row.current_assets),
            current_liabilities=f(row.current_liabilities),
            cash_and_equivalents=f(row.cash_and_equivalents),
            capital_employed=f(row.capital_employed),
            operating_cash_flow=f(row.operating_cash_flow),
            capex=f(row.capex),
            eps_basic=f(row.eps_basic),
            eps_diluted=f(row.eps_diluted),
            contingent_liabilities=f(row.contingent_liabilities),
            related_party_txn_value=f(row.related_party_txn_value),
            top_customer_revenue_share_pct=f(row.top_customer_revenue_share_pct),
            top5_customer_revenue_share_pct=f(row.top5_customer_revenue_share_pct),
            top_supplier_purchase_share_pct=f(row.top_supplier_purchase_share_pct),
            largest_segment_revenue_share_pct=f(row.largest_segment_revenue_share_pct),
            source_id=row.source_id,
        )


@dataclass(frozen=True)
class SubscriptionReading:
    category: str
    observed_at: dt.datetime
    day_index: int | None
    is_final: bool
    subscription_times: float | None
    shares_offered: int | None
    shares_bid_for: int | None
    bid_amount_inr: float | None
    source_id: int | None

    @staticmethod
    def from_orm(row: IpoSubscription) -> "SubscriptionReading":
        return SubscriptionReading(
            category=str(row.category),
            observed_at=_aware(row.observed_at),
            day_index=row.day_index,
            is_final=bool(row.is_final),
            subscription_times=to_float(row.subscription_times),
            shares_offered=row.shares_offered,
            shares_bid_for=row.shares_bid_for,
            bid_amount_inr=to_float(row.bid_amount_inr),
            source_id=row.source_id,
        )


@dataclass(frozen=True)
class PeerReading:
    name: str
    ticker: str | None
    as_of_date: dt.date | None
    pe: float | None
    price_to_book: float | None
    ev_to_ebitda: float | None
    revenue_inr: float | None
    pat_inr: float | None
    market_cap_inr: float | None
    ebitda_margin_pct: float | None
    roe_pct: float | None
    comparability_score: float | None
    comparability_rationale: str | None
    included: bool
    exclusion_reason: str | None
    source_id: int | None

    @staticmethod
    def from_orm(row: IpoPeerCompany) -> "PeerReading":
        f = to_float
        return PeerReading(
            name=row.name,
            ticker=row.ticker,
            as_of_date=row.as_of_date,
            pe=f(row.pe),
            price_to_book=f(row.price_to_book),
            ev_to_ebitda=f(row.ev_to_ebitda),
            revenue_inr=f(row.revenue_inr),
            pat_inr=f(row.pat_inr),
            market_cap_inr=f(row.market_cap_inr),
            ebitda_margin_pct=f(row.ebitda_margin_pct),
            roe_pct=f(row.roe_pct),
            comparability_score=f(row.comparability_score),
            comparability_rationale=row.comparability_rationale,
            included=bool(row.included),
            exclusion_reason=row.exclusion_reason,
            source_id=row.source_id,
        )


@dataclass(frozen=True)
class MarketReading:
    as_of_date: dt.date
    nifty50_close: float | None
    nifty50_return_1m_pct: float | None
    nifty50_return_3m_pct: float | None
    sensex_close: float | None
    sensex_return_1m_pct: float | None
    sector_index_name: str | None
    sector_index_close: float | None
    sector_index_return_1m_pct: float | None
    india_vix: float | None
    nifty_drawdown_from_52w_high_pct: float | None
    realized_volatility_20d_pct: float | None
    trailing_ipo_avg_listing_gain_pct: float | None
    trailing_ipo_window_days: int | None
    trailing_ipo_sample_size: int | None
    source_id: int | None

    @staticmethod
    def from_orm(row: IpoMarketData) -> "MarketReading":
        f = to_float
        return MarketReading(
            as_of_date=row.as_of_date,
            nifty50_close=f(row.nifty50_close),
            nifty50_return_1m_pct=f(row.nifty50_return_1m_pct),
            nifty50_return_3m_pct=f(row.nifty50_return_3m_pct),
            sensex_close=f(row.sensex_close),
            sensex_return_1m_pct=f(row.sensex_return_1m_pct),
            sector_index_name=row.sector_index_name,
            sector_index_close=f(row.sector_index_close),
            sector_index_return_1m_pct=f(row.sector_index_return_1m_pct),
            india_vix=f(row.india_vix),
            nifty_drawdown_from_52w_high_pct=f(row.nifty_drawdown_from_52w_high_pct),
            realized_volatility_20d_pct=f(row.realized_volatility_20d_pct),
            trailing_ipo_avg_listing_gain_pct=f(row.trailing_ipo_avg_listing_gain_pct),
            trailing_ipo_window_days=row.trailing_ipo_window_days,
            trailing_ipo_sample_size=row.trailing_ipo_sample_size,
            source_id=row.source_id,
        )


@dataclass(frozen=True)
class GmpReading:
    observed_at: dt.datetime
    gmp_inr: float | None
    gmp_pct_of_issue_price: float | None
    source_name: str | None
    source_url: str | None

    @staticmethod
    def from_orm(row: IpoGmpObservation) -> "GmpReading":
        return GmpReading(
            observed_at=_aware(row.observed_at),
            gmp_inr=to_float(row.gmp_inr),
            gmp_pct_of_issue_price=to_float(row.gmp_pct_of_issue_price),
            source_name=row.source_name,
            source_url=row.source_url,
        )


@dataclass(frozen=True)
class RiskReading:
    category: str
    title: str
    description: str | None
    severity: str
    evidence_kind: str
    metric_name: str | None
    metric_value: float | None
    source_id: int | None

    @staticmethod
    def from_orm(row: IpoRiskFactor) -> "RiskReading":
        return RiskReading(
            category=row.category,
            title=row.title,
            description=row.description,
            severity=str(row.severity),
            evidence_kind=str(row.evidence_kind),
            metric_name=row.metric_name,
            metric_value=to_float(row.metric_value),
            source_id=row.source_id,
        )


@dataclass
class IpoContext:
    """Every input an analysis module may read, frozen at `as_of`.

    `build_context` is the only place that reads the database for analysis, so the
    as-of filter cannot be bypassed by an individual engine.
    """

    ipo_id: int
    slug: str
    company_name: str
    sector: str | None
    industry: str | None
    exchange: str
    status: str
    as_of: dt.datetime

    open_date: dt.date | None
    close_date: dt.date | None
    allotment_date: dt.date | None
    listing_date: dt.date | None

    price_band_lower: float | None
    price_band_upper: float | None
    issue_price: float | None
    face_value: float | None
    lot_size: int | None

    total_issue_size_inr: float | None
    fresh_issue_inr: float | None
    ofs_inr: float | None
    total_shares_offered: int | None
    anchor_portion_inr: float | None

    shares_outstanding_post_issue: int | None
    pre_issue_market_cap_inr: float | None
    post_issue_market_cap_inr: float | None
    promoter_holding_pre_pct: float | None
    promoter_holding_post_pct: float | None

    lead_managers: list[str] = field(default_factory=list)
    registrar: str | None = None
    objects_of_issue: list[Any] = field(default_factory=list)

    financials: list[FinancialPeriod] = field(default_factory=list)
    subscriptions: list[SubscriptionReading] = field(default_factory=list)
    peers: list[PeerReading] = field(default_factory=list)
    market: MarketReading | None = None
    gmp: list[GmpReading] = field(default_factory=list)
    risks: list[RiskReading] = field(default_factory=list)

    @property
    def effective_price(self) -> float | None:
        """Issue price if fixed, else the upper end of the band.

        The upper band is the conservative choice for gain arithmetic: using the
        lower end would inflate every computed gain percentage.
        """
        return self.issue_price if self.issue_price is not None else self.price_band_upper

    @property
    def latest_financials(self) -> FinancialPeriod | None:
        return self.financials[-1] if self.financials else None

    def final_subscription(self, category: InvestorCategory | str) -> SubscriptionReading | None:
        cat = str(category)
        rows = [s for s in self.subscriptions if s.category == cat]
        if not rows:
            return None
        final = [s for s in rows if s.is_final]
        pool = final or rows
        return max(pool, key=lambda s: s.observed_at)

    @property
    def latest_gmp(self) -> GmpReading | None:
        return max(self.gmp, key=lambda g: g.observed_at) if self.gmp else None

    def max_input_observed_at(self) -> dt.datetime | None:
        stamps: list[dt.datetime] = []
        stamps += [s.observed_at for s in self.subscriptions if s.observed_at]
        stamps += [g.observed_at for g in self.gmp if g.observed_at]
        if self.market is not None:
            stamps.append(
                dt.datetime.combine(self.market.as_of_date, dt.time.max, tzinfo=dt.timezone.utc)
            )
        for f in self.financials:
            if f.period_end:
                stamps.append(
                    dt.datetime.combine(f.period_end, dt.time.max, tzinfo=dt.timezone.utc)
                )
        return max(stamps) if stamps else None


def build_context(session: Session, ipo: Ipo, as_of: dt.datetime) -> IpoContext:
    as_of = _aware(as_of)
    as_of_date = as_of.date()

    fin_rows: Sequence[IpoFinancial] = session.scalars(
        select(IpoFinancial)
        .where(IpoFinancial.ipo_id == ipo.id)
        .order_by(IpoFinancial.fiscal_year.asc())
    ).all()
    financials = [
        FinancialPeriod.from_orm(r)
        for r in fin_rows
        if r.period_end is None or r.period_end <= as_of_date
    ]
    financials.sort(key=lambda f: (f.period_end or dt.date.min, f.fiscal_year))

    sub_rows = session.scalars(
        select(IpoSubscription)
        .where(IpoSubscription.ipo_id == ipo.id)
        .order_by(IpoSubscription.observed_at.asc())
    ).all()
    subscriptions = [
        SubscriptionReading.from_orm(r) for r in sub_rows if _aware(r.observed_at) <= as_of
    ]

    peer_rows = session.scalars(
        select(IpoPeerCompany).where(IpoPeerCompany.ipo_id == ipo.id).order_by(IpoPeerCompany.name)
    ).all()
    peers = [
        PeerReading.from_orm(r)
        for r in peer_rows
        if r.as_of_date is None or r.as_of_date <= as_of_date
    ]

    market_row = session.scalars(
        select(IpoMarketData)
        .where(IpoMarketData.ipo_id == ipo.id, IpoMarketData.as_of_date <= as_of_date)
        .order_by(IpoMarketData.as_of_date.desc())
        .limit(1)
    ).first()

    gmp_rows = session.scalars(
        select(IpoGmpObservation)
        .where(IpoGmpObservation.ipo_id == ipo.id)
        .order_by(IpoGmpObservation.observed_at.asc())
    ).all()
    gmp = [GmpReading.from_orm(r) for r in gmp_rows if _aware(r.observed_at) <= as_of]

    risk_rows = session.scalars(
        select(IpoRiskFactor).where(IpoRiskFactor.ipo_id == ipo.id).order_by(IpoRiskFactor.id)
    ).all()

    f = to_float
    return IpoContext(
        ipo_id=ipo.id,
        slug=ipo.slug,
        company_name=ipo.company_name,
        sector=ipo.sector,
        industry=ipo.industry,
        exchange=str(ipo.exchange),
        status=str(ipo.status),
        as_of=as_of,
        open_date=ipo.open_date,
        close_date=ipo.close_date,
        allotment_date=ipo.allotment_date,
        listing_date=ipo.listing_date,
        price_band_lower=f(ipo.price_band_lower),
        price_band_upper=f(ipo.price_band_upper),
        issue_price=f(ipo.issue_price),
        face_value=f(ipo.face_value),
        lot_size=ipo.lot_size,
        total_issue_size_inr=f(ipo.total_issue_size_inr),
        fresh_issue_inr=f(ipo.fresh_issue_inr),
        ofs_inr=f(ipo.ofs_inr),
        total_shares_offered=ipo.total_shares_offered,
        anchor_portion_inr=f(ipo.anchor_portion_inr),
        shares_outstanding_post_issue=ipo.shares_outstanding_post_issue,
        pre_issue_market_cap_inr=f(ipo.pre_issue_market_cap_inr),
        post_issue_market_cap_inr=f(ipo.post_issue_market_cap_inr),
        promoter_holding_pre_pct=f(ipo.promoter_holding_pre_pct),
        promoter_holding_post_pct=f(ipo.promoter_holding_post_pct),
        lead_managers=list(ipo.lead_managers or []),
        registrar=ipo.registrar,
        objects_of_issue=list(ipo.objects_of_issue or []),
        financials=financials,
        subscriptions=subscriptions,
        peers=peers,
        market=MarketReading.from_orm(market_row) if market_row else None,
        gmp=gmp,
        risks=[RiskReading.from_orm(r) for r in risk_rows],
    )
