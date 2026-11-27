from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound, ValidationFailed
from app.db import get_session
from app.learning.verify import ListingQuote, cross_verify, record_actual_result
from app.models import Ipo
from app.schemas.ingest import (
    ActualResultRequest,
    CsvIngestResponse,
    DocumentConfirmRequest,
    DocumentExtractResponse,
    IngestResponse,
    IpoIngestPayload,
)
from app.sources import registry
from app.sources.csv_import import CsvImportAdapter
from app.sources.derived import refresh_trailing_regime
from app.sources.manual import ManualEntryAdapter
from app.sources.rhp_pdf import RhpDocumentAdapter

router = APIRouter(prefix="/ingest", tags=["ingest"])

MAX_UPLOAD_BYTES = 80 * 1024 * 1024


def _ipo(session: Session, slug_or_id: str) -> Ipo:
    if slug_or_id.isdigit():
        ipo = session.get(Ipo, int(slug_or_id))
    else:
        ipo = session.scalars(select(Ipo).where(Ipo.slug == slug_or_id)).first()
    if ipo is None:
        raise NotFound(f"No IPO matching {slug_or_id!r}")
    return ipo


@router.post("/ipo", response_model=IngestResponse)
def ingest_ipo(
    payload: IpoIngestPayload, session: Session = Depends(get_session)
) -> IngestResponse:
    """Create or update one IPO from an operator-supplied payload with provenance."""
    adapter: ManualEntryAdapter = registry.get("manual_entry")  # type: ignore[assignment]
    result = adapter.apply(session, payload.to_payload())
    session.commit()
    return IngestResponse(**result.as_dict())


@router.post("/csv", response_model=CsvIngestResponse)
async def ingest_csv(
    kind: str = Query(..., description="ipos, financials, subscriptions, peers, market_data, gmp, risk_factors"),
    source_name: str | None = None,
    source_url: str | None = None,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
) -> CsvIngestResponse:
    """Bulk load historical rows from a CSV. Nothing is inferred for absent columns."""
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValidationFailed(f"Upload exceeds {MAX_UPLOAD_BYTES} bytes")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationFailed("CSV must be UTF-8 encoded") from exc

    adapter: CsvImportAdapter = registry.get("csv_import")  # type: ignore[assignment]
    result = adapter.load(
        session,
        kind=kind,
        text=text,
        source={
            "source_name": source_name or file.filename,
            "source_url": source_url,
            "retrieved_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        },
    )
    session.commit()
    return CsvIngestResponse(
        kind=kind, rows_received=text.count("\n"), **result.as_dict()
    )


@router.post("/document/extract", response_model=DocumentExtractResponse)
async def extract_document(
    is_drhp: bool = False,
    file: UploadFile = File(...),
) -> DocumentExtractResponse:
    """Extract financial-statement candidates from an uploaded offer document.

    Nothing is written. The response lists candidates with the page each came from, for
    the operator to confirm.
    """
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValidationFailed(f"Upload exceeds {MAX_UPLOAD_BYTES} bytes")
    if not raw.startswith(b"%PDF"):
        raise ValidationFailed("Only PDF offer documents are supported")

    target = settings.upload_dir / f"{uuid.uuid4().hex}.pdf"
    target.write_bytes(raw)

    adapter: RhpDocumentAdapter = registry.get("rhp_document")  # type: ignore[assignment]
    report = adapter.extract(target, is_drhp=is_drhp)
    return DocumentExtractResponse(**report.as_dict())


@router.post("/document/confirm", response_model=IngestResponse)
def confirm_document(
    request: DocumentConfirmRequest, session: Session = Depends(get_session)
) -> IngestResponse:
    """Persist only the extraction candidates the operator accepted."""
    adapter: RhpDocumentAdapter = registry.get("rhp_document")  # type: ignore[assignment]
    result = adapter.confirm(
        session,
        request.ipo_id,
        accepted=[c.model_dump(mode="json") for c in request.accepted],
        document_checksum=request.document_checksum,
        source_url=request.source_url,
        source_name=request.source_name,
        is_drhp=request.is_drhp,
        risk_factors=request.risk_factors,
    )
    session.commit()
    return IngestResponse(**result.as_dict())


@router.post("/{slug_or_id}/actual-result")
def ingest_actual_result(
    slug_or_id: str,
    request: ActualResultRequest,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Record a listing-day outcome and derive the realised gains."""
    ipo = _ipo(session, slug_or_id)
    quote = ListingQuote(
        exchange=str(request.exchange),
        listing_date=request.listing_date,
        open_price=request.open_price,
        day_high=request.day_high,
        day_low=request.day_low,
        close_price=request.close_price,
        volume=request.volume,
        turnover_inr=request.turnover_inr,
        source_type=str(request.source.source_type),
        source_name=request.source.source_name,
        source_url=request.source.source_url,
        retrieved_at=request.source.retrieved_at,
    )
    row = record_actual_result(
        session, ipo, quote, verified=request.verified, notes=request.notes
    )
    comparison = cross_verify(session, ipo)
    session.commit()
    return {
        "ipo": ipo.slug,
        "exchange": str(row.exchange),
        "actual_open_gain_pct": row.actual_open_gain_pct,
        "actual_close_gain_pct": row.actual_close_gain_pct,
        "is_verified": row.is_verified,
        "cross_exchange_check": comparison,
        "note": None
        if row.is_verified
        else "Stored as unverified, so it is excluded from training and model evaluation.",
    }


@router.post("/{slug_or_id}/refresh-trailing-regime")
def refresh_regime(
    slug_or_id: str,
    as_of: dt.date | None = None,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Recompute the recent-IPO listing-gain regime from verified outcomes only."""
    ipo = _ipo(session, slug_or_id)
    row = refresh_trailing_regime(session, ipo, as_of or dt.date.today())
    session.commit()
    return {
        "ipo": ipo.slug,
        "as_of_date": row.as_of_date.isoformat(),
        "trailing_ipo_avg_listing_gain_pct": row.trailing_ipo_avg_listing_gain_pct,
        "trailing_ipo_window_days": row.trailing_ipo_window_days,
        "trailing_ipo_sample_size": row.trailing_ipo_sample_size,
    }
