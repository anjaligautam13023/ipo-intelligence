from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import TRUST_TIER
from app.db import get_session
from app.models import DataCollectionLog
from app.sources import registry
from app.sources.http_provider import HttpProviderAdapter

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("")
def list_sources() -> dict[str, Any]:
    """Every adapter, whether it is configured, and the terms that apply to it."""
    return {
        "adapters": registry.describe_all(),
        "trust_tiers": TRUST_TIER,
        "note": (
            "Network adapters ship disabled. NSE and BSE publish IPO data for human "
            "readers and their terms do not permit automated retrieval, so this platform "
            "does not call them. Configure a licensed feed, or use the manual and CSV "
            "paths, which always work."
        ),
    }


@router.get("/coverage")
def coverage() -> dict[str, Any]:
    """Which data capabilities currently have a working adapter and which do not."""
    return registry.capability_coverage()


@router.post("/{adapter_name}/probe")
def probe(adapter_name: str) -> dict[str, Any]:
    """Report honestly whether a network adapter's configured endpoint answers."""
    adapter = registry.get(adapter_name)
    if not isinstance(adapter, HttpProviderAdapter):
        return {
            "adapter": adapter.name,
            "reachable": None,
            "reason": "This adapter does not use the network, so there is nothing to probe.",
        }
    return adapter.probe()


@router.get("/logs")
def logs(
    limit: int = 100,
    job_name: str | None = None,
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """Recent data-collection attempts, including the ones that failed."""
    stmt = select(DataCollectionLog).order_by(DataCollectionLog.id.desc()).limit(limit)
    if job_name:
        stmt = stmt.where(DataCollectionLog.job_name == job_name)
    rows = session.scalars(stmt).all()
    return [
        {
            "id": r.id,
            "job_name": r.job_name,
            "adapter": r.adapter,
            "ipo_id": r.ipo_id,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "duration_seconds": r.duration_seconds,
            "status": r.status,
            "records_created": r.records_created,
            "records_updated": r.records_updated,
            "records_skipped": r.records_skipped,
            "request_url": r.request_url,
            "http_status": r.http_status,
            "error_type": r.error_type,
            "message": r.message,
            "details": r.details,
        }
        for r in rows
    ]
