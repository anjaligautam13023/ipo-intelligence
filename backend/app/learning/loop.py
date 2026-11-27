from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.enums import PredictionTarget
from app.core.logging import get_logger
from app.learning.error_analysis import evaluate_prediction
from app.learning.metrics import latest_performance, recompute_performance
from app.ml import registry
from app.ml.dataset import build_training_rows
from app.models import IpoActualResult, IpoPrediction, ModelVersion
from app.prediction.calibration import MIN_CALIBRATION_OBSERVATIONS

log = get_logger(__name__)

#: New verified outcomes required since the last training run before retraining.
RETRAIN_EVERY_N_NEW_OUTCOMES = 10
#: Degradation in overall MAE against the best recorded value that triggers a rollback review.
ROLLBACK_MAE_DEGRADATION = 5.0


@dataclass
class LearningReport:
    evaluated_predictions: int = 0
    new_error_rows: int = 0
    models_reevaluated: list[str] = field(default_factory=list)
    retrained: list[dict[str, Any]] = field(default_factory=list)
    rollback_recommendations: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "evaluated_predictions": self.evaluated_predictions,
            "new_error_rows": self.new_error_rows,
            "models_reevaluated": self.models_reevaluated,
            "retrained": self.retrained,
            "rollback_recommendations": self.rollback_recommendations,
            "notes": self.notes,
        }


def evaluate_all_outstanding(session: Session) -> tuple[int, int]:
    """Score every numeric prediction against its verified outcome, once.

    Idempotent: an error row that already exists is reused, so re-running the loop
    does not inflate the sample or rewrite history.
    """
    from app.models import IpoPredictionError

    existing_pairs = {
        (e.prediction_id, e.actual_result_id)
        for e in session.scalars(select(IpoPredictionError)).all()
    }
    results = session.scalars(
        select(IpoActualResult).where(IpoActualResult.is_verified.is_(True))
    ).all()
    seen = 0
    created = 0
    for actual in results:
        predictions = session.scalars(
            select(IpoPrediction).where(
                IpoPrediction.ipo_id == actual.ipo_id, IpoPrediction.is_numeric.is_(True)
            )
        ).all()
        for prediction in predictions:
            seen += 1
            if (prediction.id, actual.id) in existing_pairs:
                continue
            if evaluate_prediction(session, prediction, actual) is not None:
                created += 1
    session.flush()
    return seen, created


def _new_outcomes_since_last_run(session: Session, target: str) -> int:
    from app.models import ModelTrainingRun

    last = session.scalars(
        select(ModelTrainingRun)
        .where(ModelTrainingRun.target == target, ModelTrainingRun.status == "success")
        .order_by(ModelTrainingRun.id.desc())
    ).first()
    rows = build_training_rows(session)
    total = sum(1 for r in rows if r.targets.get(target) is not None)
    if last is None:
        return total
    return max(total - (last.n_train or 0) - (last.n_validation or 0) - (last.n_test or 0), 0)


def _rollback_check(session: Session, target: str) -> dict[str, Any] | None:
    """Flag a production model whose live MAE has drifted far above its best reading."""
    production = registry.production_model(session, target)
    if production is None:
        return None
    current = latest_performance(session, production.id, target)
    if current is None or current.mae is None or current.n_observations < MIN_CALIBRATION_OBSERVATIONS:
        return None

    from app.models import ModelPerformance

    best = session.scalars(
        select(ModelPerformance)
        .where(
            ModelPerformance.model_version_id == production.id,
            ModelPerformance.target == target,
            ModelPerformance.segment_key == "overall",
            ModelPerformance.mae.is_not(None),
        )
        .order_by(ModelPerformance.mae.asc())
    ).first()
    if best is None or best.mae is None:
        return None
    if current.mae - best.mae < ROLLBACK_MAE_DEGRADATION:
        return None
    if production.replaced_version_id is None:
        return {
            "target": target,
            "model": production.label,
            "current_mae": current.mae,
            "best_mae": best.mae,
            "action": "manual_review",
            "reason": "MAE has degraded materially but this model replaced nothing, so "
            "there is no earlier version to roll back to.",
        }
    previous = session.get(ModelVersion, production.replaced_version_id)
    return {
        "target": target,
        "model": production.label,
        "rollback_candidate": previous.label if previous else None,
        "current_mae": current.mae,
        "best_mae": best.mae,
        "action": "rollback_recommended",
        "reason": f"Overall MAE rose from {best.mae:.2f} to {current.mae:.2f} across "
        f"{current.n_observations} verified outcomes.",
    }


def run_learning_cycle(
    session: Session,
    *,
    targets: tuple[str, ...] = (
        str(PredictionTarget.LISTING_OPEN_GAIN),
        str(PredictionTarget.LISTING_CLOSE_GAIN),
    ),
    allow_retrain: bool = True,
) -> LearningReport:
    """Evaluate outcomes, refresh performance, and retrain only when warranted.

    Weights and models are never adjusted off a single IPO: retraining waits for a
    batch of new verified outcomes and the promotion gate lives in the ML pipeline.
    """
    report = LearningReport()
    seen, created = evaluate_all_outstanding(session)
    report.evaluated_predictions = seen
    report.new_error_rows = created

    for target in targets:
        for model in registry.history(session, target):
            rows = recompute_performance(session, model, target)
            if rows and rows[0].n_observations:
                report.models_reevaluated.append(f"{model.label}/{target}")

        rollback = _rollback_check(session, target)
        if rollback:
            report.rollback_recommendations.append(rollback)

        new_outcomes = _new_outcomes_since_last_run(session, target)
        if not allow_retrain:
            report.notes.append(f"Retraining disabled for this cycle ({target}).")
            continue
        if new_outcomes < RETRAIN_EVERY_N_NEW_OUTCOMES:
            report.notes.append(
                f"{target}: {new_outcomes} new verified outcome(s) since the last training "
                f"run; {RETRAIN_EVERY_N_NEW_OUTCOMES} are required before retraining."
            )
            continue

        from app.ml.pipeline import train_target

        outcome = train_target(session, target)
        report.retrained.append(outcome.as_dict())

    session.flush()
    return report


def verify_and_learn(session: Session) -> dict[str, Any]:
    """Convenience entry point for the scheduler: evaluate, then learn."""
    started = dt.datetime.now(dt.timezone.utc)
    report = run_learning_cycle(session)
    return {
        "started_at": started.isoformat(),
        "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "min_training_observations": settings.min_training_observations,
        **report.as_dict(),
    }
