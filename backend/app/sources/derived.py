from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import SourceType, VerificationStatus
from app.core.logging import get_logger
from app.models import Ipo, IpoActualResult, IpoMarketData
from app.sources.base import FieldValue, persist_source

log = get_logger(__name__)

TRAILING_WINDOW_DAYS = 180


def trailing_ipo_regime(
    session: Session, as_of: dt.date, *, window_days: int = TRAILING_WINDOW_DAYS
) -> dict[str, Any]:
    """Average verified listing gain of issues that listed shortly before `as_of`.

    Computed from this platform's own verified outcomes, strictly before `as_of`, so it
    is usable as a feature without leaking anything about the issue being predicted.
    """
    start = as_of - dt.timedelta(days=window_days)
    rows = session.scalars(
        select(IpoActualResult).where(
            IpoActualResult.is_verified.is_(True),
            IpoActualResult.listing_date.is_not(None),
            IpoActualResult.listing_date < as_of,
            IpoActualResult.listing_date >= start,
            IpoActualResult.actual_open_gain_pct.is_not(None),
        )
    ).all()
    seen: dict[int, float] = {}
    for row in rows:
        seen.setdefault(row.ipo_id, float(row.actual_open_gain_pct))
    gains = list(seen.values())
    return {
        "as_of_date": as_of,
        "window_days": window_days,
        "sample_size": len(gains),
        "average_open_gain_pct": round(sum(gains) / len(gains), 4) if gains else None,
    }


def refresh_trailing_regime(
    session: Session, ipo: Ipo, as_of: dt.date, *, window_days: int = TRAILING_WINDOW_DAYS
) -> IpoMarketData:
    """Write the trailing regime onto the market snapshot for one IPO and date."""
    stats = trailing_ipo_regime(session, as_of, window_days=window_days)
    row = session.scalars(
        select(IpoMarketData).where(
            IpoMarketData.ipo_id == ipo.id, IpoMarketData.as_of_date == as_of
        )
    ).first()
    created = row is None
    if row is None:
        row = IpoMarketData(ipo_id=ipo.id, as_of_date=as_of)
        session.add(row)

    row.trailing_ipo_avg_listing_gain_pct = stats["average_open_gain_pct"]
    row.trailing_ipo_window_days = stats["window_days"]
    row.trailing_ipo_sample_size = stats["sample_size"]
    session.flush()

    source = persist_source(
        session,
        ipo.id,
        FieldValue(
            field_path=f"market.{as_of.isoformat()}.trailing_ipo_avg_listing_gain_pct",
            value=stats["average_open_gain_pct"],
            source_type=str(SourceType.DERIVED),
            source_name="platform verified listing outcomes",
            verification_status=str(VerificationStatus.VERIFIED)
            if stats["sample_size"]
            else str(VerificationStatus.UNAVAILABLE),
            notes=(
                f"Mean opening gain of {stats['sample_size']} verified mainboard listing(s) "
                f"in the {window_days} days before {as_of.isoformat()}."
            ),
        ),
        entity_table="ipo_market_data",
        entity_id=row.id,
    )
    if row.source_id is None:
        row.source_id = source.id
    session.flush()
    log.info(
        "Trailing regime for %s at %s: %s%% over %s listing(s)%s",
        ipo.slug,
        as_of.isoformat(),
        stats["average_open_gain_pct"],
        stats["sample_size"],
        " (new snapshot)" if created else "",
    )
    return row


def refresh_all_pending(session: Session, as_of: dt.date | None = None) -> dict[str, Any]:
    """Refresh the trailing regime for every IPO that has not listed yet."""
    as_of = as_of or dt.date.today()
    pending = session.scalars(
        select(Ipo).where(
            Ipo.is_mainboard.is_(True),
            (Ipo.listing_date.is_(None)) | (Ipo.listing_date >= as_of),
        )
    ).all()
    for ipo in pending:
        refresh_trailing_regime(session, ipo, as_of)
    return {
        "as_of": as_of.isoformat(),
        "ipos_updated": [i.slug for i in pending],
        "regime": trailing_ipo_regime(session, as_of),
    }
