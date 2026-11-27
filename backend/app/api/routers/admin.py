from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFound
from app.db import get_session
from app.jobs import tasks
from app.jobs.scheduler import describe_schedule
from app.models import FactorWeight
from app.scoring.factors import DEFAULT_WEIGHT_SET, SEED_WEIGHT_CAVEAT, SEED_WEIGHTS

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/health")
def health(session: Session = Depends(get_session)) -> dict[str, Any]:
    try:
        session.execute(text("SELECT 1"))
        database = "ok"
    except Exception as exc:  # noqa: BLE001 - health must report, not raise
        database = f"error: {exc}"
    return {
        "status": "ok" if database == "ok" else "degraded",
        "environment": settings.environment,
        "database": database,
        "scheduler_enabled": settings.enable_scheduler,
        "network_adapters_enabled": settings.allow_network_adapters,
    }


@router.get("/jobs")
def list_jobs() -> dict[str, Any]:
    return {
        "jobs": sorted(tasks.JOBS),
        "schedule": describe_schedule(),
        "scheduler_enabled": settings.enable_scheduler,
    }


@router.post("/jobs/{job_name}/run")
def run_job(job_name: str) -> dict[str, Any]:
    """Run a scheduled job immediately. Results report skips and failures honestly."""
    job = tasks.JOBS.get(job_name)
    if job is None:
        raise NotFound(f"No job named {job_name!r}. Available: {sorted(tasks.JOBS)}")
    return job()


@router.get("/factor-weights")
def factor_weights(session: Session = Depends(get_session)) -> dict[str, Any]:
    rows = session.scalars(select(FactorWeight).order_by(FactorWeight.weight_set)).all()
    return {
        "caveat": SEED_WEIGHT_CAVEAT,
        "active_weight_set": DEFAULT_WEIGHT_SET,
        "seed_weights": SEED_WEIGHTS,
        "stored": [
            {
                "weight_set": r.weight_set,
                "factor_key": r.factor_key,
                "weight": r.weight,
                "is_active": r.is_active,
                "empirically_validated": r.empirically_validated,
                "rationale": r.rationale,
                "effective_from": r.effective_from.isoformat() if r.effective_from else None,
            }
            for r in rows
        ],
    }


@router.get("/config")
def config() -> dict[str, Any]:
    """Non-secret configuration that affects what the platform will and will not do."""
    return {
        "environment": settings.environment,
        "min_evidence_completeness": settings.min_evidence_completeness,
        "min_training_observations": settings.min_training_observations,
        "ml_promotion_min_mae_gain": settings.ml_promotion_min_mae_gain,
        "allow_network_adapters": settings.allow_network_adapters,
        "enable_scheduler": settings.enable_scheduler,
        "scheduler_timezone": settings.scheduler_timezone,
        "providers": {
            "exchange": settings.exchange_provider,
            "exchange_base_url_configured": bool(settings.exchange_base_url),
            "exchange_api_key_configured": bool(settings.exchange_api_key),
            "market_data": settings.market_data_provider,
            "market_data_base_url_configured": bool(settings.market_data_base_url),
            "market_data_api_key_configured": bool(settings.market_data_api_key),
            "gmp": settings.gmp_provider,
            "gmp_base_url_configured": bool(settings.gmp_base_url),
        },
    }
