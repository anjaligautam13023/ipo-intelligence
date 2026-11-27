from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import PredictionTarget
from app.db import get_session
from app.learning.loop import run_learning_cycle, verify_and_learn
from app.learning.metrics import attribution_counts, errors_for, performance_trend, summarise
from app.learning.verify import pending_verification
from app.models import Ipo, IpoPredictionError, ModelVersion
from app.schemas.learning import LearningCycleResponse, PredictionErrorOut

router = APIRouter(prefix="/learning", tags=["learning"])


@router.post("/cycle", response_model=LearningCycleResponse)
def cycle(
    allow_retrain: bool = Query(True),
    session: Session = Depends(get_session),
) -> LearningCycleResponse:
    """Evaluate verified outcomes, refresh performance, retrain when warranted."""
    if allow_retrain:
        payload = verify_and_learn(session)
    else:
        report = run_learning_cycle(session, allow_retrain=False)
        from app.core.config import settings

        payload = {
            "started_at": "",
            "finished_at": "",
            "min_training_observations": settings.min_training_observations,
            **report.as_dict(),
        }
    session.commit()
    return LearningCycleResponse(**payload)


@router.get("/errors", response_model=list[PredictionErrorOut])
def errors(
    target: PredictionTarget | None = None,
    model_version_id: int | None = None,
    limit: int = 200,
    session: Session = Depends(get_session),
) -> list[PredictionErrorOut]:
    stmt = select(IpoPredictionError).order_by(IpoPredictionError.id.desc()).limit(limit)
    if target is not None:
        stmt = stmt.where(IpoPredictionError.target == str(target))
    if model_version_id is not None:
        stmt = stmt.where(IpoPredictionError.model_version_id == model_version_id)
    return [PredictionErrorOut.model_validate(r) for r in session.scalars(stmt).all()]


@router.get("/predicted-vs-actual")
def predicted_vs_actual(
    target: PredictionTarget = PredictionTarget.LISTING_OPEN_GAIN,
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """Points for the predicted-against-actual chart, newest last."""
    rows = session.scalars(
        select(IpoPredictionError)
        .where(IpoPredictionError.target == str(target))
        .order_by(IpoPredictionError.id.asc())
    ).all()
    out: list[dict[str, Any]] = []
    for r in rows:
        ipo = session.get(Ipo, r.ipo_id)
        model = session.get(ModelVersion, r.model_version_id)
        out.append(
            {
                "ipo_id": r.ipo_id,
                "slug": ipo.slug if ipo else None,
                "company_name": ipo.company_name if ipo else None,
                "listing_date": ipo.listing_date.isoformat() if ipo and ipo.listing_date else None,
                "predicted_gain_pct": r.predicted_gain_pct,
                "actual_gain_pct": r.actual_gain_pct,
                "error_pct_points": r.error_pct_points,
                "direction_correct": r.direction_correct,
                "interval_covered": r.interval_covered,
                "scenario_bracketed": r.scenario_bracketed,
                "model": model.label if model else None,
                "segments": r.segment_tags,
            }
        )
    return out


@router.get("/summary")
def summary(
    target: PredictionTarget = PredictionTarget.LISTING_OPEN_GAIN,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Overall and segmented accuracy, plus why predictions missed."""
    rows = errors_for(session, target=str(target))
    segments: dict[str, dict[str, Any]] = {}
    for key in ("subscription_band", "issue_size_band", "sector", "market_regime"):
        buckets: dict[str, list[IpoPredictionError]] = {}
        for r in rows:
            buckets.setdefault((r.segment_tags or {}).get(key) or "unknown", []).append(r)
        segments[key] = {k: summarise(v) for k, v in sorted(buckets.items())}
    return {
        "target": str(target),
        "overall": summarise(rows),
        "attribution_counts": attribution_counts(rows),
        "segments": segments,
    }


@router.get("/trend")
def trend(
    target: PredictionTarget = PredictionTarget.LISTING_OPEN_GAIN,
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """Accuracy over time across model versions."""
    return performance_trend(session, str(target))


@router.get("/pending-verification")
def pending(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    """IPOs past their listing date with no verified exchange outcome recorded."""
    return [
        {
            "ipo_id": i.id,
            "slug": i.slug,
            "company_name": i.company_name,
            "listing_date": i.listing_date.isoformat() if i.listing_date else None,
            "issue_price": float(i.issue_price) if i.issue_price is not None else None,
        }
        for i in pending_verification(session)
    ]
