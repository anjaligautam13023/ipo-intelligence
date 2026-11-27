from __future__ import annotations

import datetime as dt
from collections import Counter
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analysis.context import build_context
from app.analysis.evidence import run_full_analysis
from app.core.enums import IpoStatus, PredictionTarget
from app.core.errors import NotFound
from app.db import get_session
from app.models import Ipo, IpoActualResult, IpoPrediction, IpoSource, ModelVersion
from app.schemas.ipo import (
    ActualResultOut,
    IpoDetail,
    IpoListResponse,
    IpoSummary,
    PredictionTeaser,
)
from app.scoring.engine import score_ipo

router = APIRouter(prefix="/ipos", tags=["ipos"])


def _get_ipo(session: Session, slug_or_id: str) -> Ipo:
    if slug_or_id.isdigit():
        ipo = session.get(Ipo, int(slug_or_id))
    else:
        ipo = session.scalars(select(Ipo).where(Ipo.slug == slug_or_id)).first()
    if ipo is None:
        raise NotFound(f"No IPO matching {slug_or_id!r}")
    return ipo


def _teasers(session: Session, ipo_id: int) -> list[PredictionTeaser]:
    out: list[PredictionTeaser] = []
    for target in PredictionTarget:
        row = session.scalars(
            select(IpoPrediction)
            .where(
                IpoPrediction.ipo_id == ipo_id,
                IpoPrediction.target == str(target),
                IpoPrediction.superseded_by_id.is_(None),
            )
            .order_by(IpoPrediction.prediction_timestamp.desc(), IpoPrediction.id.desc())
        ).first()
        if row is None:
            continue
        model = session.get(ModelVersion, row.model_version_id)
        out.append(
            PredictionTeaser(
                target=str(row.target),
                is_numeric=bool(row.is_numeric),
                base_gain_pct=row.base_gain_pct,
                bearish_gain_pct=row.bearish_gain_pct,
                bullish_gain_pct=row.bullish_gain_pct,
                interval_lower_gain_pct=row.interval_lower_gain_pct,
                interval_upper_gain_pct=row.interval_upper_gain_pct,
                evidence_completeness=row.evidence_completeness,
                refusal_reason=row.refusal_reason,
                model_version=model.label if model else None,
                prediction_timestamp=row.prediction_timestamp,
            )
        )
    return out


@router.get("", response_model=IpoListResponse)
def list_ipos(
    session: Session = Depends(get_session),
    status: IpoStatus | None = None,
    sector: str | None = None,
    listing_from: dt.date | None = None,
    listing_to: dt.date | None = None,
    min_issue_size_inr: Decimal | None = None,
    max_issue_size_inr: Decimal | None = None,
    min_expected_gain_pct: float | None = None,
    max_expected_gain_pct: float | None = None,
    search: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> IpoListResponse:
    """Filterable IPO list. Gain filters match the latest non-superseded prediction."""
    stmt = select(Ipo).where(Ipo.is_mainboard.is_(True))
    if status is not None:
        stmt = stmt.where(Ipo.status == str(status))
    if sector:
        stmt = stmt.where(Ipo.sector == sector)
    if listing_from is not None:
        stmt = stmt.where(Ipo.listing_date >= listing_from)
    if listing_to is not None:
        stmt = stmt.where(Ipo.listing_date <= listing_to)
    if min_issue_size_inr is not None:
        stmt = stmt.where(Ipo.total_issue_size_inr >= min_issue_size_inr)
    if max_issue_size_inr is not None:
        stmt = stmt.where(Ipo.total_issue_size_inr <= max_issue_size_inr)
    if search:
        pattern = f"%{search.lower()}%"
        stmt = stmt.where(func.lower(Ipo.company_name).like(pattern))

    rows = list(session.scalars(stmt.order_by(Ipo.open_date.desc(), Ipo.id.desc())).all())

    if min_expected_gain_pct is not None or max_expected_gain_pct is not None:
        kept = []
        for ipo in rows:
            latest = session.scalars(
                select(IpoPrediction)
                .where(
                    IpoPrediction.ipo_id == ipo.id,
                    IpoPrediction.is_numeric.is_(True),
                    IpoPrediction.superseded_by_id.is_(None),
                )
                .order_by(IpoPrediction.prediction_timestamp.desc())
            ).first()
            gain = latest.base_gain_pct if latest else None
            if gain is None:
                continue
            if min_expected_gain_pct is not None and gain < min_expected_gain_pct:
                continue
            if max_expected_gain_pct is not None and gain > max_expected_gain_pct:
                continue
            kept.append(ipo)
        rows = kept

    counts = Counter(str(r.status) for r in rows)
    page = rows[offset : offset + limit]
    return IpoListResponse(
        total=len(rows),
        limit=limit,
        offset=offset,
        items=[IpoSummary.model_validate(r) for r in page],
        status_counts=dict(counts),
    )


@router.get("/sectors", response_model=list[str])
def list_sectors(session: Session = Depends(get_session)) -> list[str]:
    rows = session.scalars(select(Ipo.sector).where(Ipo.sector.is_not(None)).distinct()).all()
    return sorted({r for r in rows if r})


@router.get("/{slug_or_id}", response_model=IpoDetail)
def get_ipo(slug_or_id: str, session: Session = Depends(get_session)) -> IpoDetail:
    ipo = _get_ipo(session, slug_or_id)
    detail = IpoDetail.model_validate(ipo)
    detail.predictions = _teasers(session, ipo.id)
    detail.actual_results = [
        ActualResultOut.model_validate(r)
        for r in session.scalars(
            select(IpoActualResult).where(IpoActualResult.ipo_id == ipo.id)
        ).all()
    ]
    detail.source_count = len(
        session.scalars(select(IpoSource.id).where(IpoSource.ipo_id == ipo.id)).all()
    )
    return detail


@router.get("/{slug_or_id}/analysis")
def get_analysis(
    slug_or_id: str,
    as_of: dt.datetime | None = None,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Full analysis for one IPO at a timestamp, with every formula and missing input."""
    ipo = _get_ipo(session, slug_or_id)
    moment = as_of or dt.datetime.now(dt.timezone.utc)
    ctx = build_context(session, ipo, moment)
    bundle = run_full_analysis(ctx)
    scoring = score_ipo(bundle)
    return {
        "ipo": {"id": ipo.id, "slug": ipo.slug, "company_name": ipo.company_name},
        "as_of": moment.isoformat(),
        "effective_price": ctx.effective_price,
        "analysis": bundle.as_dict(),
        "scoring": scoring.as_dict(),
    }


@router.get("/{slug_or_id}/sources")
def get_sources(slug_or_id: str, session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    """Every provenance row for one IPO, newest first."""
    ipo = _get_ipo(session, slug_or_id)
    rows = session.scalars(
        select(IpoSource)
        .where(IpoSource.ipo_id == ipo.id)
        .order_by(IpoSource.retrieved_at.desc(), IpoSource.id.desc())
    ).all()
    return [
        {
            "id": r.id,
            "field_path": r.field_path,
            "entity_table": r.entity_table,
            "entity_id": r.entity_id,
            "value_text": r.value_text,
            "value_numeric": float(r.value_numeric) if r.value_numeric is not None else None,
            "source_type": r.source_type,
            "source_name": r.source_name,
            "source_url": r.source_url,
            "document_page": r.document_page,
            "retrieved_at": r.retrieved_at.isoformat() if r.retrieved_at else None,
            "published_at": r.published_at.isoformat() if r.published_at else None,
            "verification_status": r.verification_status,
            "confidence": r.confidence,
            "is_official": r.is_official,
            "notes": r.notes,
        }
        for r in rows
    ]


@router.get("/{slug_or_id}/gmp")
def get_gmp(slug_or_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Grey market premium history, always labelled unofficial."""
    ipo = _get_ipo(session, slug_or_id)
    ctx = build_context(session, ipo, dt.datetime.now(dt.timezone.utc))
    from app.analysis.gmp import analyse_gmp

    return analyse_gmp(ctx).as_dict()
