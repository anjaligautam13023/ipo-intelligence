from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import PredictionTarget
from app.core.errors import NotFound
from app.db import get_session
from app.ml import registry as model_registry
from app.ml.backtest import compare_gmp_contribution, run_backtest
from app.ml.dataset import CORE_FEATURES, GMP_FEATURES, build_training_rows
from app.ml.pipeline import train_target
from app.models import ModelPerformance, ModelTrainingRun, ModelVersion
from app.prediction.calibration import MIN_CALIBRATION_OBSERVATIONS, load_calibration
from app.schemas.learning import ModelPerformanceOut, ModelVersionOut, TrainingRunOut
from app.scoring.factors import FACTORS, SEED_WEIGHT_CAVEAT, SEED_WEIGHTS

router = APIRouter(prefix="/models", tags=["models"])


@router.get("", response_model=list[ModelVersionOut])
def list_versions(
    target: PredictionTarget | None = None, session: Session = Depends(get_session)
) -> list[ModelVersionOut]:
    rows = model_registry.history(session, str(target) if target else None)
    return [ModelVersionOut.model_validate(r) for r in rows]


@router.get("/factors")
def factor_definitions() -> dict[str, Any]:
    """The transparent scoring model's factors, signals and score mappings."""
    return {
        "weight_caveat": SEED_WEIGHT_CAVEAT,
        "weights": SEED_WEIGHTS,
        "factors": [
            {
                "key": f.key,
                "label": f.label,
                "default_weight": f.default_weight,
                "description": f.description,
                "signals": [
                    {
                        "key": s.key,
                        "label": s.label,
                        "source_metric": f"{s.block}.{s.metric}",
                        "weight_within_factor": s.weight,
                        "mapping": s.mapping,
                        "rationale": s.rationale,
                    }
                    for s in f.signals
                ],
            }
            for f in FACTORS
        ],
    }


@router.get("/features")
def feature_list() -> dict[str, Any]:
    return {
        "core_features": list(CORE_FEATURES),
        "gmp_features": list(GMP_FEATURES),
        "note": (
            "Grey market premium features are excluded from the core model. They enter "
            "only through a separately fitted variant whose out-of-sample contribution is "
            "measured against the core model."
        ),
    }


@router.get("/calibration")
def calibration(
    target: PredictionTarget = PredictionTarget.LISTING_OPEN_GAIN,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """The mapping that turns the evidence score into a gain percentage, if it exists."""
    cal = load_calibration(session, str(target))
    return {
        **cal.as_dict(),
        "explanation": (
            "This mapping is fitted on verified listing outcomes only. Until "
            f"{MIN_CALIBRATION_OBSERVATIONS} outcomes exist, no numeric listing-gain "
            "prediction is published."
        ),
    }


@router.get("/dataset")
def dataset_summary(session: Session = Depends(get_session)) -> dict[str, Any]:
    """How much verified training data exists, and what it covers."""
    rows = build_training_rows(session)
    by_target = {
        str(t): sum(1 for r in rows if r.targets.get(str(t)) is not None)
        for t in PredictionTarget
    }
    return {
        "total_rows": len(rows),
        "rows_by_target": by_target,
        "min_calibration_observations": MIN_CALIBRATION_OBSERVATIONS,
        "earliest_listing": min((r.listing_date for r in rows if r.listing_date), default=None),
        "latest_listing": max((r.listing_date for r in rows if r.listing_date), default=None),
        "mean_evidence_completeness": round(
            sum(r.evidence_completeness for r in rows) / len(rows), 4
        )
        if rows
        else None,
        "segments": {
            key: sorted({r.segments.get(key, "unknown") for r in rows})
            for key in ("sector", "subscription_band", "issue_size_band", "market_regime")
        },
    }


@router.post("/train", response_model=dict)
def train(
    target: PredictionTarget = PredictionTarget.LISTING_OPEN_GAIN,
    promote_if_better: bool = Query(True, description="Promote only if the gate is met."),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Train candidates on chronological splits and promote one only if it earns it."""
    outcome = train_target(session, str(target), promote_if_better=promote_if_better)
    session.commit()
    return outcome.as_dict()


@router.get("/runs", response_model=list[TrainingRunOut])
def training_runs(
    target: PredictionTarget | None = None,
    limit: int = 50,
    session: Session = Depends(get_session),
) -> list[TrainingRunOut]:
    stmt = select(ModelTrainingRun).order_by(ModelTrainingRun.id.desc()).limit(limit)
    if target is not None:
        stmt = stmt.where(ModelTrainingRun.target == str(target))
    return [TrainingRunOut.model_validate(r) for r in session.scalars(stmt).all()]


@router.get("/performance", response_model=list[ModelPerformanceOut])
def performance(
    target: PredictionTarget = PredictionTarget.LISTING_OPEN_GAIN,
    segment_key: str = "overall",
    session: Session = Depends(get_session),
) -> list[ModelPerformanceOut]:
    rows = session.scalars(
        select(ModelPerformance)
        .where(ModelPerformance.target == str(target), ModelPerformance.segment_key == segment_key)
        .order_by(ModelPerformance.evaluated_at.desc())
    ).all()
    return [ModelPerformanceOut.model_validate(r) for r in rows]


@router.post("/{model_version_id}/promote", response_model=ModelVersionOut)
def promote(
    model_version_id: int,
    reason: str = Query(..., min_length=5, description="Why this version is being promoted."),
    session: Session = Depends(get_session),
) -> ModelVersionOut:
    mv = session.get(ModelVersion, model_version_id)
    if mv is None:
        raise NotFound(f"No model version with id {model_version_id}")
    model_registry.promote(session, mv, reason=f"Manual promotion: {reason}")
    session.commit()
    return ModelVersionOut.model_validate(mv)


@router.post("/rollback", response_model=ModelVersionOut)
def rollback(
    target: PredictionTarget = PredictionTarget.LISTING_OPEN_GAIN,
    reason: str = Query(..., min_length=5),
    session: Session = Depends(get_session),
) -> ModelVersionOut:
    """Return production to the version the current one replaced."""
    mv = model_registry.rollback(session, str(target), reason)
    session.commit()
    return ModelVersionOut.model_validate(mv)


@router.get("/backtest")
def backtest(
    target: PredictionTarget = PredictionTarget.LISTING_OPEN_GAIN,
    use_gmp: bool = False,
    include_points: bool = False,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Walk-forward backtest of the transparent model over verified history."""
    report = run_backtest(session, str(target), use_gmp=use_gmp).as_dict()
    if not include_points:
        report.pop("points", None)
        report.pop("skipped", None)
    return report


@router.get("/gmp-contribution")
def gmp_contribution(
    target: PredictionTarget = PredictionTarget.LISTING_OPEN_GAIN,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Whether the unofficial GMP signal measurably improves out-of-sample error."""
    return compare_gmp_contribution(session, str(target))
