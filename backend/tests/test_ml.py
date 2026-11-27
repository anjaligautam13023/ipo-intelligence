from __future__ import annotations

import pytest

from app.core.enums import ML_MODEL_KINDS, ModelStage
from app.ml import registry as model_registry
from app.ml.backtest import compare_gmp_contribution, run_backtest, walk_forward_scoring_backtest
from app.ml.dataset import CORE_FEATURES, GMP_FEATURES, build_training_rows
from app.ml.pipeline import predict_with_model, train_target
from app.prediction.calibration import MIN_CALIBRATION_OBSERVATIONS
from tests.conftest import make_ipo


def seed_history(session, count: int) -> None:
    from seed.synthetic_history import generate

    generate(session, count=count, seed=24680)
    session.commit()


class TestFeatureSet:
    def test_gmp_is_not_a_core_feature(self):
        assert not set(GMP_FEATURES) & set(CORE_FEATURES)

    def test_feature_names_are_unique(self):
        assert len(set(CORE_FEATURES)) == len(CORE_FEATURES)


class TestTrainingGate:
    def test_no_training_below_the_minimum(self, session):
        seed_history(session, 40)
        outcome = train_target(session, "listing_open_gain_pct")
        assert outcome.trained is False
        assert "are required before" in outcome.reason
        assert outcome.model_version is None

    def test_training_records_chronological_splits(self, session):
        seed_history(session, 150)
        outcome = train_target(session, "listing_open_gain_pct")
        session.commit()
        assert outcome.trained is True
        run = outcome.run
        assert run.train_end <= run.validation_start
        assert run.validation_end <= run.test_start
        assert run.config["split"] == "chronological"
        assert run.leakage_checks["chronological"] is True
        assert run.dataset_fingerprint

    def test_training_compares_against_both_benchmarks(self, session):
        seed_history(session, 150)
        outcome = train_target(session, "listing_open_gain_pct")
        session.commit()
        assert outcome.run.baseline_test_mae is not None
        assert outcome.run.test_mae is not None
        assert len(outcome.candidates) == 3

    def test_promotion_requires_beating_the_benchmarks(self, session):
        seed_history(session, 150)
        outcome = train_target(session, "listing_open_gain_pct")
        session.commit()
        run = outcome.run
        if outcome.promoted:
            assert run.test_mae <= run.baseline_test_mae
            assert outcome.model_version.stage == str(ModelStage.PRODUCTION)
            assert outcome.model_version.promotion_reason
        else:
            assert outcome.model_version.stage == str(ModelStage.REJECTED)
            assert outcome.reason

    def test_promoted_model_carries_a_residual_calibration(self, session):
        seed_history(session, 150)
        outcome = train_target(session, "listing_open_gain_pct")
        session.commit()
        if outcome.promoted:
            payload = outcome.model_version.residual_calibration
            assert payload["n_observations"] >= MIN_CALIBRATION_OBSERVATIONS
            assert payload["residual_quantiles"]
            assert payload["source"] == "chronological held-out test block"

    def test_artifact_hash_is_enforced(self, session):
        seed_history(session, 150)
        outcome = train_target(session, "listing_open_gain_pct")
        session.commit()
        model = outcome.model_version
        rows = build_training_rows(session)
        value = predict_with_model(model, rows[-1])
        assert isinstance(value, float)

        model.artifact_sha256 = "0" * 64
        session.flush()
        with pytest.raises(Exception):
            predict_with_model(model, rows[-1])

    def test_promoted_model_is_used_for_prediction(self, session):
        seed_history(session, 150)
        outcome = train_target(session, "listing_open_gain_pct")
        session.commit()
        if not outcome.promoted:
            pytest.skip("Candidate did not pass the promotion gate on this fixture")
        from app.prediction.service import generate_prediction

        ipo = make_ipo(session, name="Ml Issuer Limited")
        prediction = generate_prediction(session, ipo)
        session.commit()
        assert prediction.model_version.id == outcome.model_version.id
        assert prediction.calibration.mode == "ml_model"
        assert str(prediction.model_version.kind) in ML_MODEL_KINDS

    def test_production_model_is_recorded_in_the_registry(self, session):
        seed_history(session, 150)
        train_target(session, "listing_open_gain_pct")
        session.commit()
        production = model_registry.production_model(session, "listing_open_gain_pct")
        assert production is not None
        assert production.stage == str(ModelStage.PRODUCTION)


class TestBacktest:
    def test_walk_forward_skips_the_warm_up_period(self, session):
        seed_history(session, 60)
        report = run_backtest(session, "listing_open_gain_pct")
        assert report.n_skipped >= MIN_CALIBRATION_OBSERVATIONS
        assert report.n_evaluated > 0
        assert all(
            point.training_observations >= MIN_CALIBRATION_OBSERVATIONS for point in report.points
        )

    def test_each_point_only_saw_earlier_listings(self, session):
        seed_history(session, 60)
        rows = build_training_rows(session)
        report = walk_forward_scoring_backtest(rows, "listing_open_gain_pct")
        by_date = sorted(rows, key=lambda r: r.listing_date)
        for point in report.points:
            position = next(i for i, r in enumerate(by_date) if r.ipo_id == point.ipo_id)
            assert point.training_observations <= position

    def test_metrics_are_reported(self, session):
        seed_history(session, 60)
        report = run_backtest(session, "listing_open_gain_pct")
        assert report.mae is not None
        assert report.rmse is not None
        assert 0.0 <= report.directional_accuracy <= 1.0
        assert report.interval_nominal_coverage == pytest.approx(0.8)

    def test_segment_metrics_cover_the_dimensions(self, session):
        seed_history(session, 60)
        report = run_backtest(session, "listing_open_gain_pct")
        assert set(report.segment_metrics) == {
            "sector",
            "subscription_band",
            "issue_size_band",
            "market_regime",
        }

    def test_scoring_model_beats_a_constant_on_the_fixture(self, session):
        seed_history(session, 120)
        report = run_backtest(session, "listing_open_gain_pct")
        import statistics

        rows = [r for r in build_training_rows(session) if r.listing_date]
        actuals = [r.targets["listing_open_gain_pct"] for r in rows]
        constant = statistics.mean(actuals)
        constant_mae = statistics.mean(abs(a - constant) for a in actuals)
        assert report.mae < constant_mae

    def test_gmp_comparison_returns_a_verdict(self, session):
        seed_history(session, 60)
        result = compare_gmp_contribution(session, "listing_open_gain_pct")
        assert result["verdict"] in {"gmp_helps", "gmp_does_not_help", "insufficient_data"}
        assert "unofficial" in result["note"]

    def test_backtest_is_empty_without_history(self, session):
        report = run_backtest(session, "listing_open_gain_pct")
        assert report.n_evaluated == 0
        assert report.mae is None
