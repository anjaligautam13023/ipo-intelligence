from __future__ import annotations

import datetime as dt
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import (
    Exchange,
    InvestorCategory,
    IpoStatus,
    RiskEvidenceKind,
    RiskSeverity,
    SourceType,
    VerificationStatus,
)
from app.core.errors import DuplicateRecord, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.models import (
    Ipo,
    IpoFinancial,
    IpoGmpObservation,
    IpoMarketData,
    IpoPeerCompany,
    IpoRiskFactor,
    IpoSubscription,
)
from app.sources.base import FieldValue, persist_source

log = get_logger(__name__)

#: Multipliers that convert a reported unit into absolute rupees.
UNIT_MULTIPLIERS: dict[str, Decimal] = {
    "absolute": Decimal("1"),
    "rupees": Decimal("1"),
    "inr": Decimal("1"),
    "thousand": Decimal("1000"),
    "lakh": Decimal("100000"),
    "lac": Decimal("100000"),
    "million": Decimal("1000000"),
    "crore": Decimal("10000000"),
    "cr": Decimal("10000000"),
    "billion": Decimal("1000000000"),
}

MONEY_FIELDS = {
    "revenue",
    "other_income",
    "ebitda",
    "depreciation",
    "finance_cost",
    "pbt",
    "pat",
    "exceptional_items",
    "total_assets",
    "total_equity",
    "total_debt",
    "current_assets",
    "current_liabilities",
    "inventory",
    "cash_and_equivalents",
    "capital_employed",
    "ebit",
    "operating_cash_flow",
    "capex",
    "contingent_liabilities",
    "related_party_txn_value",
}

IPO_MONEY_FIELDS = {
    "total_issue_size_inr",
    "fresh_issue_inr",
    "ofs_inr",
    "anchor_portion_inr",
    "pre_issue_market_cap_inr",
    "post_issue_market_cap_inr",
}

IPO_SCALAR_FIELDS = {
    "company_name",
    "symbol",
    "isin",
    "sector",
    "industry",
    "exchange",
    "status",
    "open_date",
    "close_date",
    "allotment_date",
    "refund_date",
    "listing_date",
    "price_band_lower",
    "price_band_upper",
    "issue_price",
    "face_value",
    "lot_size",
    "total_shares_offered",
    "shares_outstanding_post_issue",
    "promoter_holding_pre_pct",
    "promoter_holding_post_pct",
    "lead_managers",
    "registrar",
    "objects_of_issue",
    "rhp_url",
    "drhp_url",
    "notes",
    "is_mainboard",
} | IPO_MONEY_FIELDS

DATE_FIELDS = {"open_date", "close_date", "allotment_date", "refund_date", "listing_date"}
DECIMAL_FIELDS = {
    "price_band_lower",
    "price_band_upper",
    "issue_price",
    "face_value",
} | IPO_MONEY_FIELDS
INT_FIELDS = {"lot_size", "total_shares_offered", "shares_outstanding_post_issue"}
FLOAT_FIELDS = {"promoter_holding_pre_pct", "promoter_holding_post_pct"}


def slugify(value: str) -> str:
    normalised = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    normalised = re.sub(r"[^a-zA-Z0-9]+", "-", normalised).strip("-").lower()
    return re.sub(r"-{2,}", "-", normalised)


def ipo_slug(company_name: str, open_date: dt.date | None) -> str:
    base = slugify(company_name)
    if open_date is not None:
        return f"{base}-{open_date.isoformat()}"
    return base


def to_date(value: Any) -> dt.date | None:
    if value in (None, ""):
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y", "%d %B %Y", "%b %d, %Y"):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValidationFailed(f"Unrecognised date format: {value!r}")


def to_datetime(value: Any) -> dt.datetime:
    if isinstance(value, dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
    if isinstance(value, dt.date):
        return dt.datetime.combine(value, dt.time.min, tzinfo=dt.timezone.utc)
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationFailed(f"Unrecognised timestamp: {value!r}") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def to_decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value).replace(",", "").strip())
    except InvalidOperation as exc:
        raise ValidationFailed(f"Not a number: {value!r}") from exc


def unit_multiplier(unit: str | None) -> Decimal:
    if not unit:
        return Decimal("1")
    key = str(unit).strip().lower()
    if key not in UNIT_MULTIPLIERS:
        raise ValidationFailed(
            f"Unknown reported unit {unit!r}. Supported: {sorted(UNIT_MULTIPLIERS)}"
        )
    return UNIT_MULTIPLIERS[key]


def _coerce_ipo_field(name: str, value: Any, multiplier: Decimal) -> Any:
    if value in (None, ""):
        return None
    if name in DATE_FIELDS:
        return to_date(value)
    if name in IPO_MONEY_FIELDS:
        d = to_decimal(value)
        return None if d is None else d * multiplier
    if name in DECIMAL_FIELDS:
        return to_decimal(value)
    if name in INT_FIELDS:
        return int(float(str(value).replace(",", "")))
    if name in FLOAT_FIELDS:
        return float(value)
    if name == "is_mainboard":
        return bool(value) if isinstance(value, bool) else str(value).strip().lower() in {"1", "true", "yes", "y"}
    if name in {"lead_managers", "objects_of_issue"}:
        if isinstance(value, (list, tuple)):
            return list(value)
        return [part.strip() for part in str(value).split(";") if part.strip()]
    if name == "exchange":
        text = str(value).strip().upper()
        mapping = {"NSE": Exchange.NSE, "BSE": Exchange.BSE, "NSE+BSE": Exchange.BOTH, "BOTH": Exchange.BOTH}
        if text not in mapping:
            raise ValidationFailed(f"Unknown exchange {value!r}")
        return str(mapping[text])
    if name == "status":
        text = str(value).strip().lower()
        try:
            return str(IpoStatus(text))
        except ValueError as exc:
            raise ValidationFailed(f"Unknown IPO status {value!r}") from exc
    return value


def _source_meta(payload: dict[str, Any]) -> dict[str, Any]:
    meta = payload.get("source") or {}
    source_type = str(meta.get("source_type") or SourceType.MANUAL_ENTRY)
    try:
        SourceType(source_type)
    except ValueError as exc:
        raise ValidationFailed(f"Unknown source_type {source_type!r}") from exc
    return {
        "source_type": source_type,
        "source_name": meta.get("source_name"),
        "source_url": meta.get("source_url"),
        "document_page": meta.get("document_page"),
        "retrieved_at": to_datetime(meta["retrieved_at"]) if meta.get("retrieved_at") else None,
        "published_at": to_datetime(meta["published_at"]) if meta.get("published_at") else None,
        "verification_status": str(meta.get("verification_status") or VerificationStatus.REPORTED),
        "confidence": meta.get("confidence"),
        "notes": meta.get("notes"),
    }


def _field_value(field_path: str, value: Any, meta: dict[str, Any]) -> FieldValue:
    kwargs = {k: v for k, v in meta.items() if v is not None}
    return FieldValue(field_path=field_path, value=value, **kwargs)


def upsert_ipo(
    session: Session, payload: dict[str, Any], *, allow_update: bool = True
) -> tuple[Ipo, bool, list[str]]:
    """Create or update one IPO and record provenance for every field written.

    Identity is (company_name, open_date) through the slug, so repeated ingestion of
    the same issue updates it instead of creating a duplicate row.
    """
    company = (payload.get("company_name") or "").strip()
    if not company:
        raise ValidationFailed("company_name is required")

    open_date = to_date(payload.get("open_date"))
    slug = payload.get("slug") or ipo_slug(company, open_date)
    meta = _source_meta(payload)
    multiplier = unit_multiplier(payload.get("reported_unit"))

    existing = session.scalars(select(Ipo).where(Ipo.slug == slug)).first()
    if existing is not None and not allow_update:
        raise DuplicateRecord(
            f"IPO {slug} already exists", detail={"ipo_id": existing.id, "slug": slug}
        )

    ipo = existing or Ipo(slug=slug, company_name=company)
    created = existing is None
    if created:
        session.add(ipo)

    written: list[str] = []
    for name in IPO_SCALAR_FIELDS:
        if name not in payload:
            continue
        value = _coerce_ipo_field(name, payload[name], multiplier)
        if value is None:
            continue
        if getattr(ipo, name, None) != value:
            setattr(ipo, name, value)
            written.append(name)

    if ipo.is_mainboard is None:
        ipo.is_mainboard = True
    elif ipo.is_mainboard is False:
        raise ValidationFailed(
            "This platform tracks mainboard issues only; is_mainboard must be true.",
            detail={"slug": slug},
        )

    session.flush()

    for name in written:
        persist_source(
            session,
            ipo.id,
            _field_value(f"ipo.{name}", getattr(ipo, name), meta),
            entity_table="ipos",
            entity_id=ipo.id,
        )

    log.info("%s IPO %s (%d field(s) written)", "Created" if created else "Updated", slug, len(written))
    return ipo, created, written


def get_ipo(session: Session, ipo_id: int) -> Ipo:
    ipo = session.get(Ipo, ipo_id)
    if ipo is None:
        raise NotFound(f"No IPO with id {ipo_id}")
    return ipo


def add_financials(
    session: Session, ipo: Ipo, rows: Iterable[dict[str, Any]], meta: dict[str, Any]
) -> tuple[int, int]:
    """Insert or update reported fiscal periods, converting units to absolute rupees."""
    created = updated = 0
    for row in rows:
        fiscal_year = str(row.get("fiscal_year") or "").strip()
        if not fiscal_year:
            raise ValidationFailed("fiscal_year is required on every financial row")
        multiplier = unit_multiplier(row.get("reported_unit"))
        is_restated = bool(row.get("is_restated", False))

        existing = session.scalars(
            select(IpoFinancial).where(
                IpoFinancial.ipo_id == ipo.id,
                IpoFinancial.fiscal_year == fiscal_year,
                IpoFinancial.is_restated.is_(is_restated),
            )
        ).first()
        record = existing or IpoFinancial(
            ipo_id=ipo.id, fiscal_year=fiscal_year, is_restated=is_restated
        )
        if existing is None:
            session.add(record)
            created += 1
        else:
            updated += 1

        record.reported_unit = str(row.get("reported_unit") or "absolute")
        record.period_end = to_date(row.get("period_end"))
        record.months_in_period = int(row["months_in_period"]) if row.get("months_in_period") else None
        record.is_audited = row.get("is_audited")

        for name in MONEY_FIELDS:
            if name in row:
                value = to_decimal(row[name])
                setattr(record, name, None if value is None else value * multiplier)

        for name in ("eps_basic", "eps_diluted"):
            if name in row:
                setattr(record, name, to_decimal(row[name]))

        for name in (
            "top_customer_revenue_share_pct",
            "top5_customer_revenue_share_pct",
            "top_supplier_purchase_share_pct",
            "largest_segment_revenue_share_pct",
        ):
            if row.get(name) is not None:
                setattr(record, name, float(row[name]))

        session.flush()
        src = persist_source(
            session,
            ipo.id,
            _field_value(f"financials.{fiscal_year}", f"revenue={record.revenue} pat={record.pat}", meta),
            entity_table="ipo_financials",
            entity_id=record.id,
        )
        record.source_id = src.id
        session.flush()
    return created, updated


def add_subscriptions(
    session: Session, ipo: Ipo, rows: Iterable[dict[str, Any]], meta: dict[str, Any]
) -> tuple[int, int]:
    created = updated = 0
    for row in rows:
        category = str(row.get("category") or "").strip().lower()
        try:
            InvestorCategory(category)
        except ValueError as exc:
            raise ValidationFailed(f"Unknown investor category {category!r}") from exc
        observed_at = to_datetime(row.get("observed_at") or dt.datetime.now(dt.timezone.utc))

        existing = session.scalars(
            select(IpoSubscription).where(
                IpoSubscription.ipo_id == ipo.id,
                IpoSubscription.category == category,
                IpoSubscription.observed_at == observed_at,
            )
        ).first()
        record = existing or IpoSubscription(
            ipo_id=ipo.id, category=category, observed_at=observed_at
        )
        if existing is None:
            session.add(record)
            created += 1
        else:
            updated += 1

        record.day_index = int(row["day_index"]) if row.get("day_index") else None
        record.is_final = bool(row.get("is_final", False))
        record.subscription_times = (
            float(row["subscription_times"]) if row.get("subscription_times") is not None else None
        )
        record.shares_offered = int(row["shares_offered"]) if row.get("shares_offered") else None
        record.shares_bid_for = int(row["shares_bid_for"]) if row.get("shares_bid_for") else None
        record.bid_amount_inr = to_decimal(row.get("bid_amount_inr"))

        if (
            record.subscription_times is None
            and record.shares_bid_for is not None
            and record.shares_offered
        ):
            record.subscription_times = record.shares_bid_for / record.shares_offered

        session.flush()
        src = persist_source(
            session,
            ipo.id,
            _field_value(
                f"subscription.{category}.{observed_at.isoformat()}",
                record.subscription_times,
                meta,
            ),
            entity_table="ipo_subscriptions",
            entity_id=record.id,
        )
        record.source_id = src.id
        session.flush()
    return created, updated


def add_peers(
    session: Session, ipo: Ipo, rows: Iterable[dict[str, Any]], meta: dict[str, Any]
) -> tuple[int, int]:
    """Insert comparables. A peer without a rationale is stored but excluded from medians."""
    created = updated = 0
    for row in rows:
        name = str(row.get("name") or "").strip()
        if not name:
            raise ValidationFailed("Each peer needs a name")
        existing = session.scalars(
            select(IpoPeerCompany).where(
                IpoPeerCompany.ipo_id == ipo.id, IpoPeerCompany.name == name
            )
        ).first()
        record = existing or IpoPeerCompany(ipo_id=ipo.id, name=name)
        if existing is None:
            session.add(record)
            created += 1
        else:
            updated += 1

        multiplier = unit_multiplier(row.get("reported_unit"))
        record.ticker = row.get("ticker")
        record.as_of_date = to_date(row.get("as_of_date"))
        record.pe = to_decimal(row.get("pe"))
        record.price_to_book = to_decimal(row.get("price_to_book"))
        record.ev_to_ebitda = to_decimal(row.get("ev_to_ebitda"))
        for money in ("revenue_inr", "pat_inr", "market_cap_inr"):
            value = to_decimal(row.get(money))
            setattr(record, money, None if value is None else value * multiplier)
        record.ebitda_margin_pct = (
            float(row["ebitda_margin_pct"]) if row.get("ebitda_margin_pct") is not None else None
        )
        record.roe_pct = float(row["roe_pct"]) if row.get("roe_pct") is not None else None
        record.comparability_rationale = row.get("comparability_rationale")
        record.comparability_score = (
            float(row["comparability_score"]) if row.get("comparability_score") is not None else None
        )
        if not record.comparability_rationale:
            record.included = False
            record.exclusion_reason = (
                "No business and financial comparison was recorded, so the peer is not "
                "defensible for a valuation median."
            )
        else:
            record.included = bool(row.get("included", True))
            record.exclusion_reason = row.get("exclusion_reason")

        session.flush()
        src = persist_source(
            session,
            ipo.id,
            _field_value(f"peer.{slugify(name)}.pe", record.pe, meta),
            entity_table="ipo_peer_companies",
            entity_id=record.id,
        )
        record.source_id = src.id
        session.flush()
    return created, updated


def add_market_data(
    session: Session, ipo: Ipo, rows: Iterable[dict[str, Any]], meta: dict[str, Any]
) -> tuple[int, int]:
    created = updated = 0
    for row in rows:
        as_of = to_date(row.get("as_of_date"))
        if as_of is None:
            raise ValidationFailed("as_of_date is required on every market data row")
        existing = session.scalars(
            select(IpoMarketData).where(
                IpoMarketData.ipo_id == ipo.id, IpoMarketData.as_of_date == as_of
            )
        ).first()
        record = existing or IpoMarketData(ipo_id=ipo.id, as_of_date=as_of)
        if existing is None:
            session.add(record)
            created += 1
        else:
            updated += 1

        for name in ("nifty50_close", "sensex_close", "sector_index_close"):
            if name in row:
                setattr(record, name, to_decimal(row[name]))
        for name in (
            "nifty50_return_1m_pct",
            "nifty50_return_3m_pct",
            "sensex_return_1m_pct",
            "sector_index_return_1m_pct",
            "india_vix",
            "nifty_drawdown_from_52w_high_pct",
            "realized_volatility_20d_pct",
            "trailing_ipo_avg_listing_gain_pct",
        ):
            if row.get(name) is not None:
                setattr(record, name, float(row[name]))
        record.sector_index_name = row.get("sector_index_name")
        if row.get("trailing_ipo_window_days") is not None:
            record.trailing_ipo_window_days = int(row["trailing_ipo_window_days"])
        if row.get("trailing_ipo_sample_size") is not None:
            record.trailing_ipo_sample_size = int(row["trailing_ipo_sample_size"])

        session.flush()
        src = persist_source(
            session,
            ipo.id,
            _field_value(f"market.{as_of.isoformat()}.nifty50_close", record.nifty50_close, meta),
            entity_table="ipo_market_data",
            entity_id=record.id,
        )
        record.source_id = src.id
        session.flush()
    return created, updated


def add_gmp_observations(
    session: Session, ipo: Ipo, rows: Iterable[dict[str, Any]], meta: dict[str, Any]
) -> tuple[int, int]:
    """Insert grey market premium readings, always flagged unofficial and unverified."""
    created = updated = 0
    for row in rows:
        observed_at = to_datetime(row.get("observed_at") or dt.datetime.now(dt.timezone.utc))
        source_name = row.get("source_name") or meta.get("source_name")
        existing = session.scalars(
            select(IpoGmpObservation).where(
                IpoGmpObservation.ipo_id == ipo.id,
                IpoGmpObservation.observed_at == observed_at,
                IpoGmpObservation.source_name == source_name,
            )
        ).first()
        record = existing or IpoGmpObservation(
            ipo_id=ipo.id, observed_at=observed_at, source_name=source_name
        )
        if existing is None:
            session.add(record)
            created += 1
        else:
            updated += 1

        record.gmp_inr = to_decimal(row.get("gmp_inr"))
        record.kostak_inr = to_decimal(row.get("kostak_inr"))
        record.subject_to_sauda_inr = to_decimal(row.get("subject_to_sauda_inr"))
        record.source_url = row.get("source_url") or meta.get("source_url")
        record.is_unofficial = True

        price = ipo.issue_price or ipo.price_band_upper
        if row.get("gmp_pct_of_issue_price") is not None:
            record.gmp_pct_of_issue_price = float(row["gmp_pct_of_issue_price"])
        elif record.gmp_inr is not None and price:
            record.gmp_pct_of_issue_price = float(record.gmp_inr / price * 100)

        session.flush()
        persist_source(
            session,
            ipo.id,
            FieldValue(
                field_path=f"gmp.{observed_at.isoformat()}",
                value=record.gmp_inr,
                source_type=str(SourceType.UNOFFICIAL_GMP),
                source_name=source_name,
                source_url=record.source_url,
                verification_status=str(VerificationStatus.UNVERIFIED),
                notes="Grey market premium is unofficial and unverifiable.",
            ),
            entity_table="ipo_gmp_observations",
            entity_id=record.id,
        )
        session.flush()
    return created, updated


def add_risk_factors(
    session: Session, ipo: Ipo, rows: Iterable[dict[str, Any]], meta: dict[str, Any]
) -> tuple[int, int]:
    """Insert risk disclosures. Without a source they are marked analytical, not sourced."""
    created = updated = 0
    for row in rows:
        title = str(row.get("title") or "").strip()
        category = str(row.get("category") or "general").strip()
        if not title:
            raise ValidationFailed("Each risk factor needs a title")
        existing = session.scalars(
            select(IpoRiskFactor).where(
                IpoRiskFactor.ipo_id == ipo.id,
                IpoRiskFactor.category == category,
                IpoRiskFactor.title == title,
            )
        ).first()
        record = existing or IpoRiskFactor(ipo_id=ipo.id, category=category, title=title)
        if existing is None:
            session.add(record)
            created += 1
        else:
            updated += 1

        record.description = row.get("description")
        severity = str(row.get("severity") or RiskSeverity.MEDIUM).lower()
        try:
            record.severity = str(RiskSeverity(severity))
        except ValueError as exc:
            raise ValidationFailed(f"Unknown risk severity {severity!r}") from exc
        record.metric_name = row.get("metric_name")
        record.metric_value = float(row["metric_value"]) if row.get("metric_value") is not None else None
        record.detected_at = dt.datetime.now(dt.timezone.utc)

        has_source = bool(row.get("source_url") or meta.get("source_url"))
        record.evidence_kind = str(
            RiskEvidenceKind.SOURCED if has_source else RiskEvidenceKind.ANALYTICAL_OBSERVATION
        )

        session.flush()
        src = persist_source(
            session,
            ipo.id,
            _field_value(f"risk.{category}.{slugify(title)}", title, {**meta, **{
                "source_url": row.get("source_url") or meta.get("source_url")
            }}),
            entity_table="ipo_risk_factors",
            entity_id=record.id,
        )
        record.source_id = src.id
        session.flush()
    return created, updated


def ingest_bundle(session: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Apply a complete IPO payload: core fields plus any child collections present."""
    ipo, created, written = upsert_ipo(session, payload)
    meta = _source_meta(payload)
    summary: dict[str, Any] = {
        "ipo_id": ipo.id,
        "slug": ipo.slug,
        "created": created,
        "fields_written": written,
    }
    mapping = (
        ("financials", add_financials),
        ("subscriptions", add_subscriptions),
        ("peers", add_peers),
        ("market_data", add_market_data),
        ("gmp_observations", add_gmp_observations),
        ("risk_factors", add_risk_factors),
    )
    for key, fn in mapping:
        rows = payload.get(key)
        if not rows:
            continue
        c, u = fn(session, ipo, rows, meta)
        summary[key] = {"created": c, "updated": u}
    return summary
