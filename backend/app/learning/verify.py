from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import Exchange, IpoStatus, SourceType, VerificationStatus
from app.core.errors import ValidationFailed
from app.core.logging import get_logger
from app.models import Ipo, IpoActualResult, IpoSource

log = get_logger(__name__)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def gain_pct(
    price: Decimal | float | None, issue_price: Decimal | float | None
) -> float | None:
    """((price - issue_price) / issue_price) * 100, in exact Decimal arithmetic."""
    if price is None or issue_price is None:
        return None
    p = price if isinstance(price, Decimal) else Decimal(str(price))
    base = issue_price if isinstance(issue_price, Decimal) else Decimal(str(issue_price))
    if base <= 0:
        return None
    return float((p - base) / base * Decimal("100"))


@dataclass
class ListingQuote:
    """A listing-day price set as reported by one exchange."""

    exchange: str
    listing_date: dt.date
    open_price: Decimal | float | None = None
    day_high: Decimal | float | None = None
    day_low: Decimal | float | None = None
    close_price: Decimal | float | None = None
    volume: int | None = None
    turnover_inr: Decimal | float | None = None
    source_type: str = str(SourceType.EXCHANGE_NSE)
    source_name: str | None = None
    source_url: str | None = None
    retrieved_at: dt.datetime | None = None


def record_actual_result(
    session: Session,
    ipo: Ipo,
    quote: ListingQuote,
    *,
    verified: bool,
    notes: str | None = None,
) -> IpoActualResult:
    """Store a listing outcome and derive the realised gains.

    `verified` must only be set for data taken from an official exchange record. An
    unverified row is kept for display but is excluded from training and from model
    evaluation, which is what stops the loop from learning from its own estimates.
    """
    issue_price = ipo.issue_price
    if issue_price is None:
        raise ValidationFailed(
            "Cannot record a listing outcome without a fixed issue price",
            detail={"ipo": ipo.slug},
        )
    if quote.open_price is None and quote.close_price is None:
        raise ValidationFailed(
            "A listing outcome needs at least an opening or a closing price",
            detail={"ipo": ipo.slug},
        )
    if verified and quote.source_type not in {
        str(SourceType.EXCHANGE_NSE),
        str(SourceType.EXCHANGE_BSE),
    }:
        raise ValidationFailed(
            "Only an official exchange source may be marked verified",
            detail={"ipo": ipo.slug, "source_type": quote.source_type},
        )

    source = IpoSource(
        ipo_id=ipo.id,
        field_path="actual_result.listing_prices",
        entity_table="ipo_actual_results",
        value_text=(
            f"open={quote.open_price} high={quote.day_high} low={quote.day_low} "
            f"close={quote.close_price}"
        ),
        source_type=quote.source_type,
        source_name=quote.source_name,
        source_url=quote.source_url,
        retrieved_at=quote.retrieved_at or _now(),
        verification_status=str(
            VerificationStatus.VERIFIED if verified else VerificationStatus.REPORTED
        ),
        confidence=1.0 if verified else 0.6,
    )
    session.add(source)
    session.flush()

    existing = session.scalars(
        select(IpoActualResult).where(
            IpoActualResult.ipo_id == ipo.id, IpoActualResult.exchange == quote.exchange
        )
    ).first()

    row = existing or IpoActualResult(ipo_id=ipo.id, exchange=quote.exchange)
    if existing is not None and existing.is_verified and not verified:
        raise ValidationFailed(
            "A verified listing outcome will not be overwritten by an unverified one",
            detail={"ipo": ipo.slug, "exchange": quote.exchange},
        )

    def as_dec(value: Decimal | float | None) -> Decimal | None:
        if value is None:
            return None
        return value if isinstance(value, Decimal) else Decimal(str(value))

    row.listing_date = quote.listing_date
    row.issue_price_used = issue_price
    row.listing_open_price = as_dec(quote.open_price)
    row.listing_day_high = as_dec(quote.day_high)
    row.listing_day_low = as_dec(quote.day_low)
    row.listing_close_price = as_dec(quote.close_price)
    row.listing_day_volume = quote.volume
    row.listing_day_turnover_inr = as_dec(quote.turnover_inr)
    row.actual_open_gain_pct = gain_pct(quote.open_price, issue_price)
    row.actual_close_gain_pct = gain_pct(quote.close_price, issue_price)
    row.is_verified = verified
    row.verified_at = _now() if verified else None
    row.source_id = source.id
    row.notes = notes

    if existing is None:
        session.add(row)

    if ipo.status != str(IpoStatus.LISTED):
        ipo.status = str(IpoStatus.LISTED)
    if ipo.listing_date is None:
        ipo.listing_date = quote.listing_date

    session.flush()
    log.info(
        "Recorded %s listing outcome for %s: open gain %s%%, close gain %s%%",
        "verified" if verified else "unverified",
        ipo.slug,
        None if row.actual_open_gain_pct is None else f"{row.actual_open_gain_pct:.2f}",
        None if row.actual_close_gain_pct is None else f"{row.actual_close_gain_pct:.2f}",
    )
    return row


def cross_verify(session: Session, ipo: Ipo) -> dict[str, Any]:
    """Compare NSE and BSE outcomes for the same issue and report any disagreement."""
    rows = session.scalars(
        select(IpoActualResult).where(IpoActualResult.ipo_id == ipo.id)
    ).all()
    by_exchange = {str(r.exchange): r for r in rows}
    nse = by_exchange.get(str(Exchange.NSE))
    bse = by_exchange.get(str(Exchange.BSE))
    if nse is None or bse is None:
        return {
            "comparable": False,
            "reason": "Outcomes are not available from both exchanges.",
            "exchanges_present": sorted(by_exchange),
        }
    diffs = {}
    for field in ("actual_open_gain_pct", "actual_close_gain_pct"):
        a, b = getattr(nse, field), getattr(bse, field)
        diffs[field] = None if (a is None or b is None) else round(abs(a - b), 4)
    return {
        "comparable": True,
        "differences_pct_points": diffs,
        "agree_within_1pp": all(d is not None and d <= 1.0 for d in diffs.values()),
    }


def pending_verification(session: Session, as_of: dt.date | None = None) -> list[Ipo]:
    """IPOs whose listing date has passed but which have no verified outcome yet."""
    as_of = as_of or dt.date.today()
    verified_ids = {
        r.ipo_id
        for r in session.scalars(
            select(IpoActualResult).where(IpoActualResult.is_verified.is_(True))
        ).all()
    }
    candidates = session.scalars(
        select(Ipo).where(Ipo.listing_date.is_not(None), Ipo.listing_date <= as_of)
    ).all()
    return [i for i in candidates if i.id not in verified_ids]
