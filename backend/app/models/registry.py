from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import ModelKind, ModelStage
from app.models.base import Base, TimestampMixin


class ModelVersion(Base, TimestampMixin):
    """A deployable predictor. Old versions are archived, never deleted or edited."""

    __tablename__ = "model_versions"
    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_model_versions_name_version"),
        Index("ix_model_versions_stage_target", "stage", "target"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(
        String(32), default=ModelKind.TRANSPARENT_SCORING.value, nullable=False
    )
    target: Mapped[str] = mapped_column(String(32), nullable=False)
    stage: Mapped[str] = mapped_column(String(16), default=ModelStage.TRAINED.value, nullable=False)

    description: Mapped[str | None] = mapped_column(Text)
    #: Exact feature order the artifact expects. Used to refuse mismatched inference.
    feature_names: Mapped[list | None] = mapped_column(JSON)
    hyperparameters: Mapped[dict | None] = mapped_column(JSON)
    #: For the transparent scoring model: the frozen factor weight set.
    factor_weight_set: Mapped[str | None] = mapped_column(String(64))
    artifact_path: Mapped[str | None] = mapped_column(Text)
    artifact_sha256: Mapped[str | None] = mapped_column(String(64))
    code_version: Mapped[str | None] = mapped_column(String(40))

    #: Residual quantiles from the promotion backtest; prediction intervals read these.
    residual_calibration: Mapped[dict | None] = mapped_column(JSON)

    promoted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    promotion_reason: Mapped[str | None] = mapped_column(Text)
    #: Audit trail: which version this one replaced, so rollback is a single lookup.
    replaced_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("model_versions.id", ondelete="SET NULL")
    )

    training_runs: Mapped[list["ModelTrainingRun"]] = relationship(back_populates="model_version")
    performances: Mapped[list["ModelPerformance"]] = relationship(back_populates="model_version")

    @property
    def label(self) -> str:
        return f"{self.name}:{self.version}"


class ModelTrainingRun(Base, TimestampMixin):
    __tablename__ = "model_training_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE"), index=True
    )
    target: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)

    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="running", nullable=False)
    message: Mapped[str | None] = mapped_column(Text)

    #: Chronological split boundaries. Random splits are rejected by the trainer.
    train_start: Mapped[dt.date | None] = mapped_column(Date)
    train_end: Mapped[dt.date | None] = mapped_column(Date)
    validation_start: Mapped[dt.date | None] = mapped_column(Date)
    validation_end: Mapped[dt.date | None] = mapped_column(Date)
    test_start: Mapped[dt.date | None] = mapped_column(Date)
    test_end: Mapped[dt.date | None] = mapped_column(Date)

    n_train: Mapped[int | None] = mapped_column(Integer)
    n_validation: Mapped[int | None] = mapped_column(Integer)
    n_test: Mapped[int | None] = mapped_column(Integer)

    train_mae: Mapped[float | None] = mapped_column(Float)
    validation_mae: Mapped[float | None] = mapped_column(Float)
    test_mae: Mapped[float | None] = mapped_column(Float)
    test_rmse: Mapped[float | None] = mapped_column(Float)
    baseline_test_mae: Mapped[float | None] = mapped_column(Float)
    scoring_model_test_mae: Mapped[float | None] = mapped_column(Float)

    feature_importance: Mapped[dict | None] = mapped_column(JSON)
    leakage_checks: Mapped[dict | None] = mapped_column(JSON)
    dataset_fingerprint: Mapped[str | None] = mapped_column(String(64))
    config: Mapped[dict | None] = mapped_column(JSON)

    model_version: Mapped[ModelVersion | None] = relationship(back_populates="training_runs")


class ModelPerformance(Base, TimestampMixin):
    """Out-of-sample performance for one (model, target, segment) as of an evaluation."""

    __tablename__ = "model_performance"
    __table_args__ = (
        Index("ix_model_performance_lookup", "model_version_id", "target", "segment_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE"), index=True
    )
    target: Mapped[str] = mapped_column(String(32), nullable=False)
    evaluated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    #: "overall", or "subscription_band", "issue_size_band", "sector", "market_regime".
    segment_key: Mapped[str] = mapped_column(String(48), default="overall", nullable=False)
    segment_value: Mapped[str | None] = mapped_column(String(80))

    n_observations: Mapped[int] = mapped_column(Integer, nullable=False)
    mae: Mapped[float | None] = mapped_column(Float)
    rmse: Mapped[float | None] = mapped_column(Float)
    mean_error: Mapped[float | None] = mapped_column(Float)
    median_absolute_error: Mapped[float | None] = mapped_column(Float)
    directional_accuracy: Mapped[float | None] = mapped_column(Float)
    scenario_classification_accuracy: Mapped[float | None] = mapped_column(Float)
    interval_coverage: Mapped[float | None] = mapped_column(Float)
    interval_nominal_coverage: Mapped[float | None] = mapped_column(Float)
    r2: Mapped[float | None] = mapped_column(Float)
    details: Mapped[dict | None] = mapped_column(JSON)

    model_version: Mapped[ModelVersion] = relationship(back_populates="performances")


class FactorWeight(Base, TimestampMixin):
    """Versioned weight for one scoring factor. A weight set is immutable once used."""

    __tablename__ = "factor_weights"
    __table_args__ = (
        UniqueConstraint("weight_set", "factor_key", name="uq_factor_weights_set_factor"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    weight_set: Mapped[str] = mapped_column(String(64), nullable=False)
    factor_key: Mapped[str] = mapped_column(String(64), nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text)
    #: True only after a backtest justified the number; seeded weights are False.
    empirically_validated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    validated_by_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("model_training_runs.id", ondelete="SET NULL")
    )
    effective_from: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
