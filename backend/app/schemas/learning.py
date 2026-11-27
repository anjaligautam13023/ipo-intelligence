from __future__ import annotations

import datetime as dt
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PredictionErrorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ipo_id: int
    target: str
    model_version_id: int
    predicted_gain_pct: float
    actual_gain_pct: float
    error_pct_points: float
    absolute_error: float
    direction_correct: bool | None = None
    scenario_bracketed: bool | None = None
    closest_scenario: str | None = None
    interval_covered: bool | None = None
    attribution: list[dict[str, Any]] | None = None
    segment_tags: dict[str, Any] | None = None
    analysed_at: dt.datetime | None = None


class LearningCycleResponse(BaseModel):
    started_at: str
    finished_at: str
    evaluated_predictions: int
    new_error_rows: int
    models_reevaluated: list[str] = Field(default_factory=list)
    retrained: list[dict[str, Any]] = Field(default_factory=list)
    rollback_recommendations: list[dict[str, Any]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    min_training_observations: int


class ModelVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: int
    name: str
    version: str
    kind: str
    target: str
    stage: str
    description: str | None = None
    factor_weight_set: str | None = None
    feature_names: list[str] | None = None
    residual_calibration: dict[str, Any] | None = None
    promoted_at: dt.datetime | None = None
    retired_at: dt.datetime | None = None
    promotion_reason: str | None = None
    replaced_version_id: int | None = None


class ModelPerformanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    model_version_id: int
    target: str
    evaluated_at: dt.datetime
    segment_key: str
    segment_value: str | None = None
    n_observations: int
    mae: float | None = None
    rmse: float | None = None
    mean_error: float | None = None
    median_absolute_error: float | None = None
    directional_accuracy: float | None = None
    scenario_classification_accuracy: float | None = None
    interval_coverage: float | None = None
    interval_nominal_coverage: float | None = None
    r2: float | None = None
    details: dict[str, Any] | None = None


class TrainingRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: int
    model_version_id: int | None = None
    target: str
    kind: str
    started_at: dt.datetime
    finished_at: dt.datetime | None = None
    status: str
    message: str | None = None
    train_start: dt.date | None = None
    train_end: dt.date | None = None
    validation_start: dt.date | None = None
    validation_end: dt.date | None = None
    test_start: dt.date | None = None
    test_end: dt.date | None = None
    n_train: int | None = None
    n_validation: int | None = None
    n_test: int | None = None
    train_mae: float | None = None
    validation_mae: float | None = None
    test_mae: float | None = None
    test_rmse: float | None = None
    baseline_test_mae: float | None = None
    scoring_model_test_mae: float | None = None
    feature_importance: dict[str, Any] | None = None
    leakage_checks: dict[str, Any] | None = None
    dataset_fingerprint: str | None = None
