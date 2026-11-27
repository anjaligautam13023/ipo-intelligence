from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import PredictionTarget
from app.core.errors import INSUFFICIENT_EVIDENCE_MESSAGE, NotFound
from app.db import get_session
from app.models import Ipo, IpoPrediction, ModelVersion
from app.prediction.charges import ChargeSchedule
from app.prediction.service import generate_prediction
from app.schemas.prediction import (
    PredictionDetail,
    PredictionRequest,
    PredictionResponse,
    PredictionSummary,
)

router = APIRouter(prefix="/predictions", tags=["predictions"])


def _ipo(session: Session, slug_or_id: str) -> Ipo:
    if slug_or_id.isdigit():
        ipo = session.get(Ipo, int(slug_or_id))
    else:
        ipo = session.scalars(select(Ipo).where(Ipo.slug == slug_or_id)).first()
    if ipo is None:
        raise NotFound(f"No IPO matching {slug_or_id!r}")
    return ipo


def _schedule(request: PredictionRequest) -> ChargeSchedule | None:
    if request.charge_overrides is None:
        return None
    overrides = {
        k: v for k, v in request.charge_overrides.model_dump(exclude_none=True).items()
    }
    return ChargeSchedule(**overrides) if overrides else None


def _detail(session: Session, row: IpoPrediction) -> PredictionDetail:
    model = session.get(ModelVersion, row.model_version_id)
    detail = PredictionDetail.model_validate(row)
    detail.model_version = model.label if model else None
    detail.model_kind = str(model.kind) if model else None
    detail.snapshot_id = row.snapshot_id
    return detail


@router.post("/{slug_or_id}", response_model=PredictionResponse)
def create_prediction(
    slug_or_id: str,
    request: PredictionRequest | None = None,
    include_analysis: bool = Query(False, description="Attach the full analysis bundle."),
    session: Session = Depends(get_session),
) -> PredictionResponse:
    """Generate a prediction, or record and return a refusal when evidence is thin.

    A refusal is not an error: the response is 200 with `produced` false and the
    standard message, because refusing is the correct outcome in that case.
    """
    request = request or PredictionRequest()
    ipo = _ipo(session, slug_or_id)
    outcome = generate_prediction(
        session,
        ipo,
        target=str(request.target),
        as_of=request.as_of,
        charge_schedule=_schedule(request),
    )
    session.commit()

    return PredictionResponse(
        produced=outcome.produced,
        message=None if outcome.produced else INSUFFICIENT_EVIDENCE_MESSAGE,
        refusal_reason=outcome.refusal_reason,
        prediction=_detail(session, outcome.prediction),
        computation=outcome.computation.as_dict() if outcome.computation else None,
        evidence_completeness=round(outcome.bundle.evidence_completeness, 4),
        missing_critical=outcome.bundle.missing_critical,
        calibration=outcome.calibration.as_dict(),
        analysis=outcome.bundle.as_dict() if include_analysis else None,
    )


@router.get("/{slug_or_id}", response_model=list[PredictionSummary])
def list_predictions(
    slug_or_id: str,
    target: PredictionTarget | None = None,
    include_superseded: bool = True,
    session: Session = Depends(get_session),
) -> list[PredictionSummary]:
    """Every prediction ever made for an IPO. Rows are append-only, never rewritten."""
    ipo = _ipo(session, slug_or_id)
    stmt = select(IpoPrediction).where(IpoPrediction.ipo_id == ipo.id)
    if target is not None:
        stmt = stmt.where(IpoPrediction.target == str(target))
    if not include_superseded:
        stmt = stmt.where(IpoPrediction.superseded_by_id.is_(None))
    rows = session.scalars(
        stmt.order_by(IpoPrediction.prediction_timestamp.desc(), IpoPrediction.id.desc())
    ).all()
    return [PredictionSummary.model_validate(r) for r in rows]


@router.get("/{slug_or_id}/latest", response_model=PredictionDetail)
def latest(
    slug_or_id: str,
    target: PredictionTarget = PredictionTarget.LISTING_OPEN_GAIN,
    session: Session = Depends(get_session),
) -> PredictionDetail:
    ipo = _ipo(session, slug_or_id)
    row = session.scalars(
        select(IpoPrediction)
        .where(
            IpoPrediction.ipo_id == ipo.id,
            IpoPrediction.target == str(target),
            IpoPrediction.superseded_by_id.is_(None),
        )
        .order_by(IpoPrediction.prediction_timestamp.desc(), IpoPrediction.id.desc())
    ).first()
    if row is None:
        raise NotFound(f"No prediction for {ipo.slug} on target {target}")
    return _detail(session, row)


@router.get("/by-id/{prediction_id}/explain")
def explain(prediction_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Everything behind one prediction: inputs, formulas, factors and sources."""
    row = session.get(IpoPrediction, prediction_id)
    if row is None:
        raise NotFound(f"No prediction with id {prediction_id}")
    model = session.get(ModelVersion, row.model_version_id)
    snapshot = row.snapshot
    return {
        "prediction": _detail(session, row).model_dump(mode="json"),
        "basic_formula": "listing_gain_pct = ((predicted_listing_price - issue_price) "
        "/ issue_price) * 100",
        "formula_trace": row.formula_trace,
        "factor_breakdown": row.factor_breakdown,
        "assumptions": row.assumptions,
        "charge_assumptions": row.charge_assumptions,
        "supporting_factors": row.supporting_factors,
        "opposing_factors": row.opposing_factors,
        "missing_information": row.missing_information,
        "model": {
            "label": model.label if model else None,
            "kind": str(model.kind) if model else None,
            "stage": str(model.stage) if model else None,
            "factor_weight_set": model.factor_weight_set if model else None,
            "residual_calibration": model.residual_calibration if model else None,
        },
        "snapshot": {
            "id": snapshot.id if snapshot else None,
            "prediction_timestamp": snapshot.prediction_timestamp.isoformat()
            if snapshot
            else None,
            "max_input_observed_at": snapshot.max_input_observed_at.isoformat()
            if snapshot and snapshot.max_input_observed_at
            else None,
            "input_hash": snapshot.input_hash if snapshot else None,
            "evidence_completeness": snapshot.evidence_completeness if snapshot else None,
            "missing_fields": snapshot.missing_fields if snapshot else None,
            "feature_vector": snapshot.feature_vector if snapshot else None,
            "source_references": snapshot.source_references if snapshot else None,
            "payload": snapshot.payload if snapshot else None,
        },
    }


@router.get("/pending/awaiting-listing", response_model=list[PredictionSummary])
def awaiting_listing(session: Session = Depends(get_session)) -> list[PredictionSummary]:
    """Predictions whose IPO has not yet produced a verified listing outcome."""
    from app.models import IpoActualResult

    verified = {
        r.ipo_id
        for r in session.scalars(
            select(IpoActualResult).where(IpoActualResult.is_verified.is_(True))
        ).all()
    }
    rows = session.scalars(
        select(IpoPrediction)
        .where(IpoPrediction.is_numeric.is_(True), IpoPrediction.superseded_by_id.is_(None))
        .order_by(IpoPrediction.prediction_timestamp.desc())
    ).all()
    return [PredictionSummary.model_validate(r) for r in rows if r.ipo_id not in verified]
