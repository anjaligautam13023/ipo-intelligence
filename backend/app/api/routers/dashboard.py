from __future__ import annotations

import datetime as dt
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.enums import IpoStatus, PredictionTarget
from app.db import get_session
from app.learning.metrics import errors_for, summarise
from app.ml import registry as model_registry
from app.ml.dataset import build_training_rows
from app.models import Ipo, IpoActualResult, IpoPrediction, IpoSource
from app.prediction.calibration import MIN_CALIBRATION_OBSERVATIONS, load_calibration

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _count(session: Session, stmt) -> int:
    return int(session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)


@router.get("")
def dashboard(
    target: PredictionTarget = PredictionTarget.LISTING_OPEN_GAIN,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Headline counts plus the platform's own measured accuracy, or why it has none."""
    today = dt.date.today()
    base = select(Ipo).where(Ipo.is_mainboard.is_(True))

    tracked = _count(session, base)
    by_status = {
        str(s): _count(session, base.where(Ipo.status == str(s))) for s in IpoStatus
    }

    awaiting_listing = _count(
        session,
        base.where(
            Ipo.status.in_(
                [
                    str(IpoStatus.CLOSED),
                    str(IpoStatus.ALLOTMENT_PENDING),
                    str(IpoStatus.LISTING_PENDING),
                ]
            )
        ),
    )
    recently_listed = _count(
        session,
        base.where(
            Ipo.status == str(IpoStatus.LISTED),
            Ipo.listing_date.is_not(None),
            Ipo.listing_date >= today - dt.timedelta(days=90),
        ),
    )

    predictions_total = _count(session, select(IpoPrediction))
    predictions_numeric = _count(
        session, select(IpoPrediction).where(IpoPrediction.is_numeric.is_(True))
    )
    refusals = predictions_total - predictions_numeric

    verified_outcomes = _count(
        session, select(IpoActualResult).where(IpoActualResult.is_verified.is_(True))
    )

    errors = errors_for(session, target=str(target))
    metrics = summarise(errors)
    calibration = load_calibration(session, str(target))
    production = model_registry.production_model(session, str(target))
    training_rows = build_training_rows(session)

    return {
        "as_of": today.isoformat(),
        "target": str(target),
        "ipos": {
            "tracked_mainboard": tracked,
            "upcoming": by_status[str(IpoStatus.UPCOMING)],
            "open": by_status[str(IpoStatus.OPEN)],
            "closed": by_status[str(IpoStatus.CLOSED)],
            "awaiting_listing": awaiting_listing,
            "listed": by_status[str(IpoStatus.LISTED)],
            "recently_listed_90d": recently_listed,
            "by_status": by_status,
        },
        "predictions": {
            "total": predictions_total,
            "numeric": predictions_numeric,
            "refused_for_insufficient_evidence": refusals,
        },
        "learning": {
            "verified_listing_outcomes": verified_outcomes,
            "training_rows": len(training_rows),
            "evaluated_predictions": metrics["n_observations"],
            "mae": metrics["mae"],
            "rmse": metrics["rmse"],
            "mean_error": metrics["mean_error"],
            "directional_accuracy": metrics["directional_accuracy"],
            "interval_coverage": metrics["interval_coverage"],
            "interval_nominal_coverage": metrics["interval_nominal_coverage"],
            "note": None
            if metrics["n_observations"]
            else "No prediction has been scored against a verified outcome yet, so the "
            "platform has no measured accuracy to report.",
        },
        "model": {
            "production": production.label if production else None,
            "production_kind": str(production.kind) if production else None,
            "calibration_available": calibration.available,
            "calibration_observations": calibration.n_observations,
            "calibration_required": MIN_CALIBRATION_OBSERVATIONS,
            "calibration_blocker": calibration.unavailable_reason,
            "min_training_observations_for_ml": settings.min_training_observations,
        },
        "data": {
            "provenance_rows": _count(session, select(IpoSource)),
            "min_evidence_completeness_for_prediction": settings.min_evidence_completeness,
        },
    }


@router.get("/upcoming")
def upcoming(limit: int = 10, session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    today = dt.date.today()
    rows = session.scalars(
        select(Ipo)
        .where(
            Ipo.is_mainboard.is_(True),
            Ipo.status.in_([str(IpoStatus.UPCOMING), str(IpoStatus.OPEN)]),
        )
        .order_by(Ipo.open_date.asc())
        .limit(limit)
    ).all()
    return [
        {
            "id": r.id,
            "slug": r.slug,
            "company_name": r.company_name,
            "status": str(r.status),
            "open_date": r.open_date.isoformat() if r.open_date else None,
            "close_date": r.close_date.isoformat() if r.close_date else None,
            "listing_date": r.listing_date.isoformat() if r.listing_date else None,
            "price_band": [
                float(r.price_band_lower) if r.price_band_lower is not None else None,
                float(r.price_band_upper) if r.price_band_upper is not None else None,
            ],
            "days_to_open": (r.open_date - today).days if r.open_date else None,
        }
        for r in rows
    ]
