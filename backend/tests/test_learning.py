from __future__ import annotations

import datetime as dt

import pytest

from app.core.enums import Exchange, SourceType
from app.core.errors import ValidationFailed
from app.learning.error_analysis import evaluate_prediction
from app.learning.loop import run_learning_cycle
from app.learning.metrics import attribution_counts, recompute_performance, summarise
from app.learning.verify import ListingQuote, cross_verify, pending_verification, record_actual_result
from app.ml import registry as model_registry
from app.prediction.service import generate_prediction
from tests.conftest import make_ipo


def seed_history(session, count: int = 60) -> None:
    from seed.synthetic_history import generate

    generate(session, count=count, seed=777)
    session.commit()


def exchange_quote(ipo, *, open_price: float, close_price: float) -> ListingQuote:
    return ListingQuote(
        exchange=str(Exchange.NSE),
        listing_date=ipo.listing_date,
        open_price=open_price,
        close_price=close_price,
        source_type=str(SourceType.EXCHANGE_NSE),
        source_name="exchange record",
    )


class TestVerification:
    def test_gains_are_derived_from_the_issue_price(self, session):
        ipo = make_ipo(session, issue_price=500.0)
        row = record_actual_result(
            session, ipo, exchange_quote(ipo, open_price=600.0, close_price=550.0), verified=True
        )
        assert row.actual_open_gain_pct == pytest.approx(20.0)
        assert row.actual_close_gain_pct == pytest.approx(10.0)

    def test_only_an_exchange_source_may_be_verified(self, session):
        ipo = make_ipo(session)
        quote = exchange_quote(ipo, open_price=600.0, close_price=610.0)
        quote = ListingQuote(
            exchange=quote.exchange,
            listing_date=quote.listing_date,
            open_price=quote.open_price,
            close_price=quote.close_price,
            source_type=str(SourceType.UNOFFICIAL_GMP),
            source_name="rumour",
        )
        with pytest.raises(ValidationFailed):
            record_actual_result(session, ipo, quote, verified=True)

    def test_a_verified_outcome_is_not_overwritten_by_an_unverified_one(self, session):
        ipo = make_ipo(session)
        record_actual_result(
            session, ipo, exchange_quote(ipo, open_price=600.0, close_price=610.0), verified=True
        )
        session.commit()
        unverified = ListingQuote(
            exchange=str(Exchange.NSE),
            listing_date=ipo.listing_date,
            open_price=10.0,
            source_type=str(SourceType.LICENSED_PROVIDER),
            source_name="provider",
        )
        with pytest.raises(ValidationFailed):
            record_actual_result(session, ipo, unverified, verified=False)

    def test_status_moves_to_listed(self, session):
        ipo = make_ipo(session)
        record_actual_result(
            session, ipo, exchange_quote(ipo, open_price=600.0, close_price=610.0), verified=True
        )
        assert str(ipo.status) == "listed"

    def test_missing_issue_price_is_refused(self, session):
        ipo = make_ipo(session)
        ipo.issue_price = None
        session.flush()
        with pytest.raises(ValidationFailed):
            record_actual_result(
                session, ipo, exchange_quote(ipo, open_price=600.0, close_price=610.0), verified=True
            )

    def test_cross_exchange_check_reports_when_not_comparable(self, session):
        ipo = make_ipo(session)
        record_actual_result(
            session, ipo, exchange_quote(ipo, open_price=600.0, close_price=610.0), verified=True
        )
        result = cross_verify(session, ipo)
        assert result["comparable"] is False

    def test_pending_verification_lists_unverified_listings(self, session):
        ipo = make_ipo(session, open_date=dt.date(2026, 1, 5))
        assert any(i.id == ipo.id for i in pending_verification(session, dt.date(2026, 12, 31)))


class TestErrorAnalysis:
    def _predicted_and_listed(self, session, *, open_price: float):
        seed_history(session)
        ipo = make_ipo(session, name="Scored Issuer Limited", issue_price=500.0)
        outcome = generate_prediction(session, ipo)
        session.commit()
        actual = record_actual_result(
            session,
            ipo,
            exchange_quote(ipo, open_price=open_price, close_price=open_price),
            verified=True,
        )
        session.commit()
        return outcome, actual

    def test_error_row_is_created(self, session):
        outcome, actual = self._predicted_and_listed(session, open_price=600.0)
        row = evaluate_prediction(session, outcome.prediction, actual)
        assert row is not None
        assert row.actual_gain_pct == pytest.approx(20.0)
        assert row.error_pct_points == pytest.approx(20.0 - outcome.prediction.base_gain_pct)
        assert row.absolute_error == abs(row.error_pct_points)

    def test_attribution_names_a_reason(self, session):
        outcome, actual = self._predicted_and_listed(session, open_price=200.0)
        row = evaluate_prediction(session, outcome.prediction, actual)
        codes = {item["code"] for item in row.attribution}
        assert codes
        assert "within_tolerance" not in codes

    def test_small_error_is_marked_within_tolerance(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Close Issuer Limited", issue_price=500.0)
        outcome = generate_prediction(session, ipo)
        session.commit()
        target_price = float(outcome.prediction.base_listing_price)
        actual = record_actual_result(
            session,
            ipo,
            exchange_quote(ipo, open_price=target_price, close_price=target_price),
            verified=True,
        )
        session.commit()
        row = evaluate_prediction(session, outcome.prediction, actual)
        assert {item["code"] for item in row.attribution} == {"within_tolerance"}

    def test_refusals_are_not_scored(self, session):
        ipo = make_ipo(session, name="Refused Issuer Limited")
        outcome = generate_prediction(session, ipo)
        session.commit()
        actual = record_actual_result(
            session, ipo, exchange_quote(ipo, open_price=600.0, close_price=610.0), verified=True
        )
        session.commit()
        assert evaluate_prediction(session, outcome.prediction, actual) is None

    def test_unverified_outcomes_are_not_scored(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Unscored Issuer Limited")
        outcome = generate_prediction(session, ipo)
        session.commit()
        actual = record_actual_result(
            session,
            ipo,
            ListingQuote(
                exchange=str(Exchange.NSE),
                listing_date=ipo.listing_date,
                open_price=600.0,
                source_type=str(SourceType.LICENSED_PROVIDER),
                source_name="provider",
            ),
            verified=False,
        )
        session.commit()
        assert evaluate_prediction(session, outcome.prediction, actual) is None

    def test_evaluation_is_idempotent(self, session):
        outcome, actual = self._predicted_and_listed(session, open_price=600.0)
        first = evaluate_prediction(session, outcome.prediction, actual)
        session.commit()
        second = evaluate_prediction(session, outcome.prediction, actual)
        assert first.id == second.id


class TestMetrics:
    def test_summarise_empty(self):
        metrics = summarise([])
        assert metrics["n_observations"] == 0
        assert metrics["mae"] is None

    def test_performance_rows_are_appended_not_updated(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Perf Issuer Limited", issue_price=500.0)
        outcome = generate_prediction(session, ipo)
        session.commit()
        actual = record_actual_result(
            session, ipo, exchange_quote(ipo, open_price=600.0, close_price=610.0), verified=True
        )
        session.commit()
        evaluate_prediction(session, outcome.prediction, actual)
        session.commit()

        model = outcome.model_version
        first = recompute_performance(session, model, "listing_open_gain_pct")
        session.commit()
        second = recompute_performance(session, model, "listing_open_gain_pct")
        session.commit()
        assert {r.id for r in first}.isdisjoint({r.id for r in second})

    def test_segmented_rows_are_written(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Segment Issuer Limited", issue_price=500.0)
        outcome = generate_prediction(session, ipo)
        session.commit()
        actual = record_actual_result(
            session, ipo, exchange_quote(ipo, open_price=600.0, close_price=610.0), verified=True
        )
        session.commit()
        evaluate_prediction(session, outcome.prediction, actual)
        session.commit()
        rows = recompute_performance(session, outcome.model_version, "listing_open_gain_pct")
        keys = {r.segment_key for r in rows}
        assert {"overall", "sector", "subscription_band", "issue_size_band", "market_regime"} <= keys

    def test_attribution_counts(self, session):
        assert attribution_counts([]) == {}


class TestLearningCycle:
    def test_cycle_reports_why_it_did_not_retrain(self, session):
        seed_history(session, count=40)
        report = run_learning_cycle(session)
        session.commit()
        assert any("required before" in note or "new verified" in note for note in report.notes) or (
            report.retrained and all(not r["trained"] for r in report.retrained)
        )

    def test_cycle_is_safe_to_run_twice(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Cycle Issuer Limited", issue_price=500.0)
        generate_prediction(session, ipo)
        session.commit()
        record_actual_result(
            session, ipo, exchange_quote(ipo, open_price=600.0, close_price=610.0), verified=True
        )
        session.commit()
        first = run_learning_cycle(session, allow_retrain=False)
        session.commit()
        second = run_learning_cycle(session, allow_retrain=False)
        session.commit()
        assert first.new_error_rows >= 1
        assert second.new_error_rows == 0


class TestModelRegistry:
    def test_scoring_model_is_registered_for_a_target(self, session):
        model = model_registry.ensure_scoring_model_version(session, "listing_open_gain_pct")
        session.commit()
        assert model.stage == "production"
        assert model.factor_weight_set

    def test_promote_archives_the_previous_version(self, session):
        from app.core.enums import ModelKind, ModelStage
        from app.models import ModelVersion

        first = model_registry.ensure_scoring_model_version(session, "listing_open_gain_pct")
        session.commit()
        second = ModelVersion(
            name="ml_listing_open_gain_pct",
            version="v1",
            kind=str(ModelKind.RIDGE),
            target="listing_open_gain_pct",
            stage=str(ModelStage.TRAINED),
        )
        session.add(second)
        session.flush()
        model_registry.promote(session, second, reason="better out-of-sample MAE")
        session.commit()
        assert second.stage == "production"
        assert first.stage == "archived"
        assert second.replaced_version_id == first.id

    def test_rollback_restores_the_replaced_version(self, session):
        from app.core.enums import ModelKind, ModelStage
        from app.models import ModelVersion

        first = model_registry.ensure_scoring_model_version(session, "listing_open_gain_pct")
        second = ModelVersion(
            name="ml_listing_open_gain_pct",
            version="v1",
            kind=str(ModelKind.RIDGE),
            target="listing_open_gain_pct",
            stage=str(ModelStage.TRAINED),
        )
        session.add(second)
        session.flush()
        model_registry.promote(session, second, reason="better")
        session.commit()
        restored = model_registry.rollback(session, "listing_open_gain_pct", "accuracy regressed")
        session.commit()
        assert restored.id == first.id
        assert first.stage == "production"
        assert second.stage == "archived"
