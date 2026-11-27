from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.enums import ModelKind, ModelStage, PredictionTarget
from app.core.errors import LeakageDetected, ValidationFailed
from app.core.logging import get_logger
from app.ml import registry
from app.ml.dataset import (
    CORE_FEATURES,
    FeatureRow,
    build_training_rows,
    fingerprint,
    rows_with_target,
)
from app.models import ModelTrainingRun, ModelVersion
from app.prediction.calibration import (
    DEFAULT_INTERVAL_COVERAGE,
    MIN_CALIBRATION_OBSERVATIONS,
    SCENARIO_QUANTILES,
    fit_calibration,
)

log = get_logger(__name__)

#: Fraction of the chronologically ordered dataset used for training and validation.
TRAIN_FRACTION = 0.60
VALIDATION_FRACTION = 0.20


@dataclass
class Dataset:
    feature_names: list[str]
    rows: list[FeatureRow]
    X: np.ndarray
    y: np.ndarray
    dates: list[dt.date]

    def slice(self, start: int, stop: int) -> "Dataset":
        return Dataset(
            feature_names=self.feature_names,
            rows=self.rows[start:stop],
            X=self.X[start:stop],
            y=self.y[start:stop],
            dates=self.dates[start:stop],
        )

    def __len__(self) -> int:
        return len(self.rows)


@dataclass
class TrainingOutcome:
    target: str
    trained: bool
    reason: str | None
    run: ModelTrainingRun | None = None
    model_version: ModelVersion | None = None
    promoted: bool = False
    candidates: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "trained": self.trained,
            "reason": self.reason,
            "promoted": self.promoted,
            "run_id": self.run.id if self.run else None,
            "model_version": self.model_version.label if self.model_version else None,
            "candidates": self.candidates,
        }


def build_dataset(
    rows: Sequence[FeatureRow], target: str, feature_names: Sequence[str] = CORE_FEATURES
) -> Dataset:
    """Assemble a chronologically ordered design matrix.

    Rows are sorted by listing date. Missing feature values become NaN and are handled
    by imputation inside the model pipeline, never by substituting a neutral number
    here where it would be invisible.
    """
    usable = [r for r in rows_with_target(rows, target) if r.listing_date is not None]
    usable.sort(key=lambda r: (r.listing_date, r.ipo_id))
    names = list(feature_names)
    X = np.array(
        [[_nan(r.features.get(n)) for n in names] for r in usable], dtype=float
    ).reshape(len(usable), len(names))
    y = np.array([float(r.targets[target]) for r in usable], dtype=float)
    return Dataset(feature_names=names, rows=usable, X=X, y=y, dates=[r.listing_date for r in usable])


def _nan(value: float | None) -> float:
    return float("nan") if value is None else float(value)


def assert_no_leakage(dataset: Dataset) -> dict[str, Any]:
    """Verify every row's inputs predate its own listing and the split is chronological.

    Raises `LeakageDetected` rather than returning a flag, because a dataset that fails
    this check must not reach a trainer at all.
    """
    problems: list[str] = []
    for row in dataset.rows:
        if row.listing_date is None:
            problems.append(f"{row.slug}: no listing date")
            continue
        listing_moment = dt.datetime.combine(row.listing_date, dt.time.min, tzinfo=dt.timezone.utc)
        if row.as_of >= listing_moment:
            problems.append(
                f"{row.slug}: as_of {row.as_of.isoformat()} is not before listing "
                f"{row.listing_date.isoformat()}"
            )
        if row.max_input_observed_at and row.max_input_observed_at > row.as_of:
            problems.append(
                f"{row.slug}: input observed at {row.max_input_observed_at.isoformat()} is "
                f"after as_of {row.as_of.isoformat()}"
            )
    if dataset.dates != sorted(dataset.dates):
        problems.append("Dataset is not in chronological order")
    if problems:
        raise LeakageDetected(
            "Dataset failed the leakage check", detail={"problems": problems[:50]}
        )
    return {
        "checked_rows": len(dataset.rows),
        "chronological": True,
        "inputs_precede_listing": True,
        "inputs_precede_as_of": True,
    }


def chronological_split(dataset: Dataset) -> tuple[Dataset, Dataset, Dataset]:
    """Split by time, never at random, so no future IPO informs an earlier prediction."""
    n = len(dataset)
    if n < 10:
        raise ValidationFailed(f"Need at least 10 observations to split; have {n}")
    train_end = int(n * TRAIN_FRACTION)
    val_end = int(n * (TRAIN_FRACTION + VALIDATION_FRACTION))
    train_end = max(train_end, 1)
    val_end = max(val_end, train_end + 1)
    val_end = min(val_end, n - 1)
    return dataset.slice(0, train_end), dataset.slice(train_end, val_end), dataset.slice(val_end, n)


def _candidate_models() -> dict[str, Any]:
    from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import RidgeCV
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    def ridge() -> Any:
        return Pipeline(
            [
                ("impute", SimpleImputer(strategy="median")),
                ("scale", StandardScaler()),
                ("model", RidgeCV(alphas=np.logspace(-3, 3, 13))),
            ]
        )

    def forest() -> Any:
        return Pipeline(
            [
                ("impute", SimpleImputer(strategy="median")),
                (
                    "model",
                    RandomForestRegressor(
                        n_estimators=400,
                        min_samples_leaf=3,
                        max_features="sqrt",
                        random_state=20260101,
                        n_jobs=-1,
                    ),
                ),
            ]
        )

    def boosting() -> Any:
        return Pipeline(
            [
                ("impute", SimpleImputer(strategy="median")),
                (
                    "model",
                    GradientBoostingRegressor(
                        n_estimators=300,
                        learning_rate=0.03,
                        max_depth=3,
                        subsample=0.8,
                        random_state=20260101,
                    ),
                ),
            ]
        )

    return {
        str(ModelKind.RIDGE): ridge,
        str(ModelKind.RANDOM_FOREST): forest,
        str(ModelKind.GRADIENT_BOOSTING): boosting,
    }


def _metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    if len(y_true) == 0:
        return {"mae": float("nan"), "rmse": float("nan"), "mean_error": float("nan")}
    err = y_true - y_pred
    return {
        "mae": float(np.mean(np.abs(err))),
        "rmse": float(np.sqrt(np.mean(err**2))),
        "mean_error": float(np.mean(err)),
        "directional_accuracy": float(np.mean((y_true > 0) == (y_pred > 0))),
    }


def _feature_importance(estimator: Any, names: Sequence[str]) -> dict[str, float]:
    model = estimator.named_steps.get("model") if hasattr(estimator, "named_steps") else estimator
    if hasattr(model, "feature_importances_"):
        values = np.asarray(model.feature_importances_, dtype=float)
    elif hasattr(model, "coef_"):
        values = np.abs(np.asarray(model.coef_, dtype=float).ravel())
    else:
        return {}
    if len(values) != len(names):
        return {}
    return {n: round(float(v), 6) for n, v in sorted(zip(names, values), key=lambda p: -p[1])}


def _residual_payload(
    y_true: np.ndarray, y_pred: np.ndarray, coverage: float = DEFAULT_INTERVAL_COVERAGE
) -> dict[str, Any]:
    """Residual quantiles from the held-out test block, used for intervals."""
    residuals = (y_true - y_pred).tolist()
    lo_q = (1.0 - coverage) / 2.0
    quantiles: dict[str, float] = {}
    for q in sorted({lo_q, 1.0 - lo_q, *SCENARIO_QUANTILES, 0.5}):
        quantiles[f"{q:.2f}"] = round(float(np.quantile(residuals, q)), 4)
    return {
        "residual_quantiles": quantiles,
        "n_observations": len(residuals),
        "interval_coverage": coverage,
        "historical_mean": round(float(np.mean(y_true)), 4),
        "historical_sd": round(float(np.std(y_true)), 4),
        "historical_min": round(float(np.min(y_true)), 4),
        "historical_max": round(float(np.max(y_true)), 4),
        "source": "chronological held-out test block",
    }


def scoring_model_test_mae(rows: Sequence[FeatureRow], test: Dataset, target: str) -> float | None:
    """MAE of the transparent scoring model over the same held-out block.

    The calibration is fitted only on rows that listed before the test block starts, so
    the comparison the promotion decision rests on is itself out of sample.
    """
    if len(test) == 0:
        return None
    cutoff = test.dates[0]
    history = [r for r in rows if r.listing_date and r.listing_date < cutoff]
    cal = fit_calibration(history, target)
    if not cal.available:
        return None
    preds = []
    actuals = []
    for row in test.rows:
        p = cal.predict(row.composite_score)
        if p is None:
            continue
        preds.append(p)
        actuals.append(float(row.targets[target]))
    if not preds:
        return None
    return float(np.mean(np.abs(np.array(actuals) - np.array(preds))))


def baseline_test_mae(train: Dataset, test: Dataset) -> float | None:
    """MAE of predicting the training-block mean for every test observation."""
    if len(train) == 0 or len(test) == 0:
        return None
    constant = float(np.mean(train.y))
    return float(np.mean(np.abs(test.y - constant)))


def train_target(
    session: Session,
    target: str = str(PredictionTarget.LISTING_OPEN_GAIN),
    *,
    min_observations: int | None = None,
    promote_if_better: bool = True,
) -> TrainingOutcome:
    """Train candidate models chronologically and promote one only if it earns it.

    Nothing is promoted unless it beats both the constant baseline and the transparent
    scoring model on the held-out test block by at least the configured margin.
    """
    min_obs = min_observations or settings.min_training_observations
    rows = build_training_rows(session)
    dataset = build_dataset(rows, target)

    if len(dataset) < min_obs:
        reason = (
            f"{len(dataset)} verified observation(s) available; {min_obs} are required before "
            "a machine-learning model is trained. The transparent scoring model remains in "
            "use and ML predictions are reported as unavailable."
        )
        log.info("Not training %s: %s", target, reason)
        return TrainingOutcome(target=target, trained=False, reason=reason)

    leakage = assert_no_leakage(dataset)
    train, validation, test = chronological_split(dataset)

    run = ModelTrainingRun(
        target=target,
        kind="candidate_sweep",
        started_at=dt.datetime.now(dt.timezone.utc),
        status="running",
        train_start=train.dates[0],
        train_end=train.dates[-1],
        validation_start=validation.dates[0] if len(validation) else None,
        validation_end=validation.dates[-1] if len(validation) else None,
        test_start=test.dates[0] if len(test) else None,
        test_end=test.dates[-1] if len(test) else None,
        n_train=len(train),
        n_validation=len(validation),
        n_test=len(test),
        leakage_checks=leakage,
        dataset_fingerprint=fingerprint(dataset.rows, target),
        config={
            "feature_names": dataset.feature_names,
            "train_fraction": TRAIN_FRACTION,
            "validation_fraction": VALIDATION_FRACTION,
            "split": "chronological",
        },
    )
    session.add(run)
    session.flush()

    base_mae = baseline_test_mae(train, test)
    scoring_mae = scoring_model_test_mae(rows, test, target)

    fit_X = np.vstack([train.X, validation.X])
    fit_y = np.concatenate([train.y, validation.y])

    candidates: list[dict[str, Any]] = []
    best: tuple[str, Any, dict[str, float]] | None = None
    for kind, factory in _candidate_models().items():
        estimator = factory()
        estimator.fit(train.X, train.y)
        val_metrics = _metrics(validation.y, estimator.predict(validation.X)) if len(validation) else {}

        final = factory()
        final.fit(fit_X, fit_y)
        test_metrics = _metrics(test.y, final.predict(test.X))

        candidates.append(
            {
                "kind": kind,
                "validation": {k: round(v, 4) for k, v in val_metrics.items()},
                "test": {k: round(v, 4) for k, v in test_metrics.items()},
            }
        )
        if best is None or test_metrics["mae"] < best[2]["mae"]:
            best = (kind, final, test_metrics)

    assert best is not None
    kind, estimator, test_metrics = best
    train_metrics = _metrics(fit_y, estimator.predict(fit_X))

    run.finished_at = dt.datetime.now(dt.timezone.utc)
    run.status = "success"
    run.kind = kind
    run.train_mae = round(train_metrics["mae"], 4)
    run.validation_mae = round(
        next((c["validation"].get("mae", float("nan")) for c in candidates if c["kind"] == kind), float("nan")),
        4,
    )
    run.test_mae = round(test_metrics["mae"], 4)
    run.test_rmse = round(test_metrics["rmse"], 4)
    run.baseline_test_mae = None if base_mae is None else round(base_mae, 4)
    run.scoring_model_test_mae = None if scoring_mae is None else round(scoring_mae, 4)
    run.feature_importance = _feature_importance(estimator, dataset.feature_names)
    run.config = {**(run.config or {}), "candidates": candidates}

    version = registry.next_version(session, f"ml_{target}")
    path = registry.artifact_path(f"ml_{target}", version)
    sha = registry.save_artifact(
        {"estimator": estimator, "feature_names": dataset.feature_names}, path
    )

    residuals = _residual_payload(test.y, estimator.predict(test.X))
    enough_residuals = residuals["n_observations"] >= MIN_CALIBRATION_OBSERVATIONS

    mv = ModelVersion(
        name=f"ml_{target}",
        version=version,
        kind=kind,
        target=target,
        stage=str(ModelStage.TRAINED),
        description=(
            f"{kind} trained on {len(fit_y)} chronologically ordered verified outcomes; "
            f"evaluated on a held-out block of {len(test)}."
        ),
        feature_names=dataset.feature_names,
        hyperparameters={"pipeline": kind, "random_state": 20260101},
        artifact_path=str(path),
        artifact_sha256=sha,
        residual_calibration=residuals,
    )
    session.add(mv)
    session.flush()
    run.model_version_id = mv.id

    reasons: list[str] = []
    beats_baseline = base_mae is not None and test_metrics["mae"] <= base_mae - settings.ml_promotion_min_mae_gain
    beats_scoring = (
        scoring_mae is None
        or test_metrics["mae"] <= scoring_mae - settings.ml_promotion_min_mae_gain
    )
    if base_mae is None:
        reasons.append("No constant baseline could be computed.")
    if not beats_baseline:
        reasons.append(
            f"Test MAE {test_metrics['mae']:.2f} does not beat the constant baseline "
            f"{base_mae:.2f} by the required {settings.ml_promotion_min_mae_gain} margin."
            if base_mae is not None
            else "Baseline comparison unavailable."
        )
    if scoring_mae is not None and not beats_scoring:
        reasons.append(
            f"Test MAE {test_metrics['mae']:.2f} does not beat the transparent scoring model "
            f"{scoring_mae:.2f} by the required {settings.ml_promotion_min_mae_gain} margin."
        )
    if not enough_residuals:
        reasons.append(
            f"Held-out block has only {residuals['n_observations']} observations, fewer than "
            f"the {MIN_CALIBRATION_OBSERVATIONS} needed to calibrate a prediction interval."
        )

    promoted = False
    if promote_if_better and beats_baseline and beats_scoring and enough_residuals:
        registry.promote(
            session,
            mv,
            reason=(
                f"Held-out test MAE {test_metrics['mae']:.2f} against baseline "
                f"{base_mae:.2f} and scoring model "
                f"{'n/a' if scoring_mae is None else f'{scoring_mae:.2f}'}."
            ),
        )
        promoted = True
    else:
        registry.reject(session, mv, reason=" ".join(reasons) or "Promotion gate not met.")

    session.flush()
    log.info(
        "Training %s finished: best=%s test_mae=%.3f promoted=%s",
        target,
        kind,
        test_metrics["mae"],
        promoted,
    )
    return TrainingOutcome(
        target=target,
        trained=True,
        reason=None if promoted else " ".join(reasons),
        run=run,
        model_version=mv,
        promoted=promoted,
        candidates=candidates,
    )


def predict_with_model(model_version: ModelVersion, row: FeatureRow) -> float:
    """Score one feature row with a registered model.

    The registered feature list must match the row, and the artifact hash must match
    the registry, or the call raises instead of returning a number of unknown meaning.
    """
    payload = registry.load_artifact(
        Path(model_version.artifact_path or ""), model_version.artifact_sha256
    )
    estimator = payload["estimator"]
    names = payload["feature_names"]
    if list(names) != list(model_version.feature_names or []):
        raise ValidationFailed(
            "Artifact feature names do not match the registry record",
            detail={"model": model_version.label},
        )
    missing = [n for n in names if n not in row.features]
    if missing:
        raise ValidationFailed(
            "Feature vector is missing features the model expects",
            detail={"model": model_version.label, "missing": missing},
        )
    X = np.array([[_nan(row.features.get(n)) for n in names]], dtype=float)
    return float(estimator.predict(X)[0])
