from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.context import build_context
from app.analysis.evidence import AnalysisBundle, run_full_analysis
from app.core.config import settings
from app.core.enums import ModelKind, PredictionTarget
from app.core.errors import INSUFFICIENT_EVIDENCE_MESSAGE, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.ml import registry
from app.ml.dataset import build_feature_row, build_training_rows
from app.models import Ipo, IpoPrediction, IpoPredictionSnapshot, ModelVersion
from app.prediction.calibration import (
    Calibration,
    fit_calibration,
    fit_gmp_calibration,
    ml_calibration,
)
from app.prediction.charges import ChargeSchedule
from app.prediction.engine import PredictionComputation, compute_prediction
from app.scoring.engine import ScoringResult, score_ipo

log = get_logger(__name__)


def canonical_hash(payload: dict[str, Any]) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


@dataclass
class PredictionOutcome:
    """What a prediction attempt produced, whether or not it yielded a number."""

    ipo_id: int
    target: str
    produced: bool
    prediction: IpoPrediction
    snapshot: IpoPredictionSnapshot
    computation: PredictionComputation | None
    refusal_reason: str | None
    bundle: AnalysisBundle
    scoring: ScoringResult
    calibration: Calibration
    model_version: ModelVersion

    def as_dict(self) -> dict[str, Any]:
        return {
            "ipo_id": self.ipo_id,
            "target": self.target,
            "produced": self.produced,
            "prediction_id": self.prediction.id,
            "snapshot_id": self.snapshot.id,
            "model_version": self.model_version.label,
            "message": None if self.produced else INSUFFICIENT_EVIDENCE_MESSAGE,
            "refusal_reason": self.refusal_reason,
            "evidence_completeness": round(self.bundle.evidence_completeness, 4),
            "missing_critical": self.bundle.missing_critical,
            "calibration": self.calibration.as_dict(),
            "computation": self.computation.as_dict() if self.computation else None,
        }


def _snapshot_payload(
    bundle: AnalysisBundle, scoring: ScoringResult, feature_row_dict: dict[str, Any]
) -> dict[str, Any]:
    return {
        "analysis": bundle.as_dict(),
        "scoring": scoring.as_dict(),
        "features": feature_row_dict,
    }


def _source_references(session: Session, ipo_id: int) -> list[dict[str, Any]]:
    from app.models import IpoSource

    rows = session.scalars(select(IpoSource).where(IpoSource.ipo_id == ipo_id)).all()
    return [
        {
            "id": r.id,
            "field_path": r.field_path,
            "source_type": r.source_type,
            "source_name": r.source_name,
            "source_url": r.source_url,
            "retrieved_at": r.retrieved_at.isoformat() if r.retrieved_at else None,
            "verification_status": r.verification_status,
            "confidence": r.confidence,
            "is_official": r.is_official,
        }
        for r in rows
    ]


def _get_or_create_snapshot(
    session: Session,
    ipo: Ipo,
    as_of: dt.datetime,
    payload: dict[str, Any],
    bundle: AnalysisBundle,
    feature_row,
) -> IpoPredictionSnapshot:
    input_hash = canonical_hash(payload)
    existing = session.scalars(
        select(IpoPredictionSnapshot).where(
            IpoPredictionSnapshot.ipo_id == ipo.id,
            IpoPredictionSnapshot.input_hash == input_hash,
        )
    ).first()
    if existing is not None:
        return existing

    snapshot = IpoPredictionSnapshot(
        ipo_id=ipo.id,
        prediction_timestamp=as_of,
        max_input_observed_at=feature_row.max_input_observed_at,
        input_hash=input_hash,
        payload=payload,
        feature_vector={**feature_row.features, **feature_row.gmp_features},
        source_references=_source_references(session, ipo.id),
        evidence_completeness=bundle.evidence_completeness,
        missing_fields=sorted(set(bundle.missing_critical + bundle.missing_all)),
    )
    session.add(snapshot)
    session.flush()
    return snapshot


def _resolve_calibration(
    session: Session,
    target: str,
    as_of: dt.datetime,
    feature_row,
    scoring: ScoringResult,
) -> tuple[Calibration, ModelVersion, Any]:
    """Pick the model that supplies the point estimate and its residual calibration.

    A promoted ML model is used only when its registered feature list matches the
    feature vector built here and its artifact hash still matches. Otherwise the
    transparent scoring model is used and the mismatch is logged.
    """
    history_cutoff = as_of.date()
    rows = build_training_rows(session, listed_before=history_cutoff)
    base = fit_calibration(rows, target)
    gmp_cal = fit_gmp_calibration(rows, target)

    production = registry.production_model(session, target)
    if production is not None and str(production.kind) in {
        str(ModelKind.LINEAR),
        str(ModelKind.RIDGE),
        str(ModelKind.RANDOM_FOREST),
        str(ModelKind.GRADIENT_BOOSTING),
        str(ModelKind.CATBOOST),
        str(ModelKind.XGBOOST),
    }:
        from app.ml.pipeline import predict_with_model

        try:
            point = predict_with_model(production, feature_row)
        except Exception as exc:  # noqa: BLE001 - a broken artifact must not fabricate a value
            log.error(
                "Promoted model %s could not score IPO %s (%s); falling back to the "
                "transparent scoring model.",
                production.label,
                feature_row.slug,
                exc,
            )
        else:
            cal = ml_calibration(
                target,
                point=point,
                residual_payload=production.residual_calibration,
                model_label=production.label,
            )
            if cal.available:
                return cal, production, gmp_cal
            log.warning(
                "Promoted model %s has no usable residual calibration; using the transparent "
                "scoring model instead.",
                production.label,
            )

    scoring_model = registry.ensure_scoring_model_version(session, target)
    return base, scoring_model, gmp_cal


def _refusal_reason(bundle: AnalysisBundle, calibration: Calibration) -> str | None:
    reasons: list[str] = []
    if bundle.missing_critical:
        reasons.append("Missing critical inputs: " + ", ".join(bundle.missing_critical) + ".")
    if bundle.evidence_completeness < settings.min_evidence_completeness:
        reasons.append(
            f"Evidence completeness is {bundle.evidence_completeness:.0%}, below the "
            f"{settings.min_evidence_completeness:.0%} minimum."
        )
    if not calibration.available:
        reasons.append(
            calibration.unavailable_reason
            or "No calibration is available to convert evidence into a gain percentage."
        )
    return " ".join(reasons) or None


def generate_prediction(
    session: Session,
    ipo: Ipo,
    *,
    target: str = str(PredictionTarget.LISTING_OPEN_GAIN),
    as_of: dt.datetime | None = None,
    charge_schedule: ChargeSchedule | None = None,
) -> PredictionOutcome:
    """Produce one prediction, or record a refusal when the evidence does not support one.

    Both outcomes are persisted. A refusal is a first-class row with `is_numeric` false
    and every numeric field left NULL, so the platform never has to invent a figure to
    have something to store.
    """
    as_of = as_of or dt.datetime.now(dt.timezone.utc)
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=dt.timezone.utc)

    feature_row = build_feature_row(session, ipo, as_of, enforce_pre_listing=False)
    ctx = build_context(session, ipo, as_of)
    bundle = run_full_analysis(ctx)
    scoring = score_ipo(bundle)

    payload = _snapshot_payload(bundle, scoring, feature_row.as_dict())
    snapshot = _get_or_create_snapshot(session, ipo, as_of, payload, bundle, feature_row)

    calibration, model_version, gmp_cal = _resolve_calibration(
        session, target, as_of, feature_row, scoring
    )

    refusal = _refusal_reason(bundle, calibration)
    price = ctx.effective_price
    if price is None:
        refusal = (refusal or "") + " No issue price or price band is available."

    existing = session.scalars(
        select(IpoPrediction).where(
            IpoPrediction.ipo_id == ipo.id,
            IpoPrediction.target == target,
            IpoPrediction.model_version_id == model_version.id,
            IpoPrediction.snapshot_id == snapshot.id,
        )
    ).first()
    if existing is not None:
        return PredictionOutcome(
            ipo_id=ipo.id,
            target=target,
            produced=bool(existing.is_numeric),
            prediction=existing,
            snapshot=snapshot,
            computation=None,
            refusal_reason=existing.refusal_reason,
            bundle=bundle,
            scoring=scoring,
            calibration=calibration,
            model_version=model_version,
        )

    if refusal:
        prediction = IpoPrediction(
            ipo_id=ipo.id,
            snapshot_id=snapshot.id,
            model_version_id=model_version.id,
            target=target,
            prediction_timestamp=as_of,
            is_numeric=False,
            refusal_reason=refusal.strip(),
            overall_score=scoring.overall_score,
            evidence_completeness=bundle.evidence_completeness,
            factor_breakdown=[f.as_dict() for f in scoring.factors],
            supporting_factors=[f.as_dict() for f in bundle.supporting],
            opposing_factors=[f.as_dict() for f in bundle.opposing],
            missing_information=sorted(set(bundle.missing_critical + bundle.missing_all)),
            assumptions={"calibration": calibration.as_dict()},
            issue_price_used=Decimal(str(price)) if price is not None else None,
            lot_size_used=ipo.lot_size,
        )
        session.add(prediction)
        session.flush()
        log.info("Refused a numeric prediction for %s: %s", ipo.slug, refusal.strip())
        return PredictionOutcome(
            ipo_id=ipo.id,
            target=target,
            produced=False,
            prediction=prediction,
            snapshot=snapshot,
            computation=None,
            refusal_reason=refusal.strip(),
            bundle=bundle,
            scoring=scoring,
            calibration=calibration,
            model_version=model_version,
        )

    computation = compute_prediction(
        target=target,
        issue_price=Decimal(str(price)),
        lot_size=ipo.lot_size,
        bundle=bundle,
        scoring=scoring,
        calibration=calibration,
        charge_schedule=charge_schedule,
        gmp_calibration=gmp_cal,
    )

    base = computation.scenarios["base"]
    bear = computation.scenarios["bearish"]
    bull = computation.scenarios["bullish"]

    prediction = IpoPrediction(
        ipo_id=ipo.id,
        snapshot_id=snapshot.id,
        model_version_id=model_version.id,
        target=target,
        prediction_timestamp=as_of,
        is_numeric=True,
        issue_price_used=computation.issue_price,
        lot_size_used=computation.lot_size,
        base_listing_price=base.listing_price,
        base_gain_pct=base.gain_pct,
        bearish_listing_price=bear.listing_price,
        bearish_gain_pct=bear.gain_pct,
        bullish_listing_price=bull.listing_price,
        bullish_gain_pct=bull.gain_pct,
        interval_lower_gain_pct=computation.interval_lower_gain_pct,
        interval_upper_gain_pct=computation.interval_upper_gain_pct,
        interval_nominal_coverage=computation.interval_nominal_coverage,
        interval_method=computation.interval_method,
        interval_calibration_n=computation.interval_calibration_n,
        gain_per_share_inr=base.gain_per_share_inr,
        gross_profit_per_lot_inr=base.gross_profit_per_lot_inr,
        net_profit_per_lot_inr=base.net_profit_per_lot_inr,
        charge_assumptions=(base.charge_breakdown or {}).get("schedule"),
        overall_score=computation.overall_score,
        evidence_completeness=computation.evidence_completeness,
        factor_breakdown=computation.factor_breakdown,
        formula_trace=computation.formula_trace,
        supporting_factors=computation.supporting_factors,
        opposing_factors=computation.opposing_factors,
        missing_information=computation.missing_information,
        assumptions=computation.assumptions,
        gmp_used=computation.gmp_used,
        gmp_contribution_pct_points=computation.gmp_contribution_pct_points,
    )
    session.add(prediction)
    session.flush()
    log.info(
        "Prediction for %s (%s): base %.2f%% [%.2f%%, %.2f%%] via %s",
        ipo.slug,
        target,
        base.gain_pct,
        computation.interval_lower_gain_pct or float("nan"),
        computation.interval_upper_gain_pct or float("nan"),
        model_version.label,
    )
    return PredictionOutcome(
        ipo_id=ipo.id,
        target=target,
        produced=True,
        prediction=prediction,
        snapshot=snapshot,
        computation=computation,
        refusal_reason=None,
        bundle=bundle,
        scoring=scoring,
        calibration=calibration,
        model_version=model_version,
    )


def generate_for_slug(
    session: Session, slug: str, **kwargs: Any
) -> PredictionOutcome:
    ipo = session.scalars(select(Ipo).where(Ipo.slug == slug)).first()
    if ipo is None:
        raise NotFound(f"No IPO with slug {slug}")
    return generate_prediction(session, ipo, **kwargs)


def latest_prediction(
    session: Session, ipo_id: int, target: str = str(PredictionTarget.LISTING_OPEN_GAIN)
) -> IpoPrediction | None:
    return session.scalars(
        select(IpoPrediction)
        .where(
            IpoPrediction.ipo_id == ipo_id,
            IpoPrediction.target == target,
            IpoPrediction.superseded_by_id.is_(None),
        )
        .order_by(IpoPrediction.prediction_timestamp.desc(), IpoPrediction.id.desc())
    ).first()


def supersede(session: Session, old: IpoPrediction, new: IpoPrediction) -> None:
    """Link an older prediction to its replacement without altering its numbers."""
    if old.id == new.id:
        raise ValidationFailed("A prediction cannot supersede itself")
    old.superseded_by_id = new.id
    session.flush()
