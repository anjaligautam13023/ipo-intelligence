from __future__ import annotations

import datetime as dt
import hashlib
import pickle
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.enums import ModelKind, ModelStage
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.models import ModelVersion
from app.scoring.factors import DEFAULT_WEIGHT_SET, SEED_WEIGHT_CAVEAT

log = get_logger(__name__)

SCORING_MODEL_NAME = "transparent_scoring"


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def artifact_path(name: str, version: str) -> Path:
    settings.artifact_dir.mkdir(parents=True, exist_ok=True)
    return settings.artifact_dir / f"{name}__{version}.pkl"


def save_artifact(obj: Any, path: Path) -> str:
    blob = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
    path.write_bytes(blob)
    return hashlib.sha256(blob).hexdigest()


def load_artifact(path: Path, expected_sha256: str | None = None) -> Any:
    """Load a model artifact, refusing one whose bytes do not match the recorded hash."""
    if not path.exists():
        raise NotFound(f"Model artifact missing at {path}")
    blob = path.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    if expected_sha256 and digest != expected_sha256:
        raise ValidationFailed(
            "Model artifact hash does not match the registry record; refusing to load it.",
            detail={"path": str(path), "expected": expected_sha256, "actual": digest},
        )
    return pickle.loads(blob)


def next_version(session: Session, name: str) -> str:
    count = len(
        session.scalars(select(ModelVersion.id).where(ModelVersion.name == name)).all()
    )
    return f"v{count + 1}"


def ensure_scoring_model_version(
    session: Session, target: str, weight_set: str = DEFAULT_WEIGHT_SET
) -> ModelVersion:
    """Get or create the transparent scoring model version for a target.

    The scoring model is always registered so that every prediction, including the
    very first, is attributable to a concrete version with a frozen weight set.
    """
    existing = session.scalars(
        select(ModelVersion).where(
            ModelVersion.name == SCORING_MODEL_NAME,
            ModelVersion.target == target,
            ModelVersion.factor_weight_set == weight_set,
        )
    ).first()
    if existing is not None:
        return existing

    has_production = session.scalars(
        select(ModelVersion).where(
            ModelVersion.target == target, ModelVersion.stage == str(ModelStage.PRODUCTION)
        )
    ).first()

    mv = ModelVersion(
        name=SCORING_MODEL_NAME,
        version=next_version(session, SCORING_MODEL_NAME),
        kind=str(ModelKind.TRANSPARENT_SCORING),
        target=target,
        stage=str(ModelStage.TRAINED) if has_production else str(ModelStage.PRODUCTION),
        description=(
            "Transparent factor-scoring model whose score is mapped to a listing gain by a "
            "calibration fitted on verified historical outcomes. " + SEED_WEIGHT_CAVEAT
        ),
        factor_weight_set=weight_set,
        promoted_at=None if has_production else _now(),
        promotion_reason=None
        if has_production
        else "Registered as the initial reference model for this target.",
    )
    session.add(mv)
    session.flush()
    log.info("Registered scoring model %s for target %s", mv.label, target)
    return mv


def production_model(session: Session, target: str) -> ModelVersion | None:
    return session.scalars(
        select(ModelVersion)
        .where(ModelVersion.target == target, ModelVersion.stage == str(ModelStage.PRODUCTION))
        .order_by(ModelVersion.id.desc())
    ).first()


def reference_scoring_model(session: Session, target: str) -> ModelVersion:
    mv = session.scalars(
        select(ModelVersion)
        .where(ModelVersion.name == SCORING_MODEL_NAME, ModelVersion.target == target)
        .order_by(ModelVersion.id.desc())
    ).first()
    if mv is None:
        mv = ensure_scoring_model_version(session, target)
    return mv


def promote(session: Session, model_version: ModelVersion, reason: str) -> ModelVersion:
    """Promote a version to production and archive the one it replaces."""
    current = production_model(session, model_version.target)
    if current is not None and current.id == model_version.id:
        return model_version
    if current is not None:
        current.stage = str(ModelStage.ARCHIVED)
        current.retired_at = _now()
        model_version.replaced_version_id = current.id
    model_version.stage = str(ModelStage.PRODUCTION)
    model_version.promoted_at = _now()
    model_version.promotion_reason = reason
    session.flush()
    log.info(
        "Promoted %s for target %s (replaced %s): %s",
        model_version.label,
        model_version.target,
        current.label if current else "nothing",
        reason,
    )
    return model_version


def reject(session: Session, model_version: ModelVersion, reason: str) -> ModelVersion:
    model_version.stage = str(ModelStage.REJECTED)
    model_version.promotion_reason = reason
    session.flush()
    return model_version


def rollback(session: Session, target: str, reason: str) -> ModelVersion:
    """Return production to the version the current one replaced."""
    current = production_model(session, target)
    if current is None:
        raise NotFound(f"No production model for target {target}")
    if current.replaced_version_id is None:
        raise ValidationFailed(
            "The production model did not replace an earlier version, so there is nothing "
            "to roll back to.",
            detail={"target": target, "model": current.label},
        )
    previous = session.get(ModelVersion, current.replaced_version_id)
    if previous is None:
        raise NotFound("The replaced model version record no longer exists")

    current.stage = str(ModelStage.ARCHIVED)
    current.retired_at = _now()
    previous.stage = str(ModelStage.PRODUCTION)
    previous.promoted_at = _now()
    previous.promotion_reason = f"Rollback from {current.label}: {reason}"
    previous.retired_at = None
    session.flush()
    log.warning("Rolled back target %s from %s to %s", target, current.label, previous.label)
    return previous


def history(session: Session, target: str | None = None) -> list[ModelVersion]:
    stmt = select(ModelVersion).order_by(ModelVersion.id.asc())
    if target:
        stmt = stmt.where(ModelVersion.target == target)
    return list(session.scalars(stmt).all())
