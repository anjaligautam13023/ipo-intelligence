from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.core.errors import INSUFFICIENT_EVIDENCE_MESSAGE
from app.prediction.calibration import (
    MIN_CALIBRATION_OBSERVATIONS,
    fit_calibration,
    fit_gmp_calibration,
    load_calibration,
)
from app.prediction.service import generate_prediction, latest_prediction, supersede
from tests.conftest import make_ipo


def seed_history(session, count: int = 60) -> None:
    from seed.synthetic_history import generate

    generate(session, count=count, seed=4242)
    session.commit()


class TestRefusal:
    def test_no_calibration_means_no_number(self, session):
        ipo = make_ipo(session)
        outcome = generate_prediction(session, ipo)
        assert outcome.produced is False
        assert outcome.prediction.is_numeric is False
        assert outcome.prediction.base_gain_pct is None
        assert outcome.prediction.bearish_gain_pct is None
        assert outcome.prediction.bullish_gain_pct is None
        assert "verified listing outcome" in outcome.refusal_reason

    def test_refusal_is_persisted_with_its_reason(self, session):
        ipo = make_ipo(session)
        outcome = generate_prediction(session, ipo)
        session.commit()
        stored = latest_prediction(session, ipo.id)
        assert stored is not None
        assert stored.is_numeric is False
        assert stored.refusal_reason
        assert stored.evidence_completeness is not None

    def test_refusal_still_records_the_analysis(self, session):
        ipo = make_ipo(session)
        outcome = generate_prediction(session, ipo)
        assert outcome.prediction.factor_breakdown
        assert outcome.snapshot.payload["analysis"]["blocks"]

    def test_thin_evidence_is_refused_even_with_calibration(self, session):
        seed_history(session)
        ipo = make_ipo(
            session,
            name="Thin Evidence Issuer Limited",
            include_financials=False,
            include_subscriptions=False,
            include_peers=False,
            include_market=False,
        )
        outcome = generate_prediction(session, ipo)
        assert outcome.produced is False
        assert "Missing critical inputs" in outcome.refusal_reason
        assert outcome.as_dict()["message"] == INSUFFICIENT_EVIDENCE_MESSAGE


class TestCalibratedPrediction:
    def test_prediction_is_produced_once_history_exists(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Fresh Issuer Limited")
        outcome = generate_prediction(session, ipo)
        assert outcome.produced is True
        assert outcome.prediction.base_gain_pct is not None
        assert outcome.calibration.available is True
        assert outcome.calibration.n_observations >= MIN_CALIBRATION_OBSERVATIONS

    def test_scenarios_are_ordered(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Ordered Issuer Limited")
        outcome = generate_prediction(session, ipo)
        p = outcome.prediction
        assert p.bearish_gain_pct < p.base_gain_pct < p.bullish_gain_pct
        assert p.bearish_listing_price < p.base_listing_price < p.bullish_listing_price

    def test_interval_brackets_the_point_estimate(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Interval Issuer Limited")
        p = generate_prediction(session, ipo).prediction
        assert p.interval_lower_gain_pct <= p.base_gain_pct <= p.interval_upper_gain_pct
        assert p.interval_nominal_coverage == pytest.approx(0.8)
        assert "residual" in p.interval_method

    def test_price_matches_the_gain_formula(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Formula Issuer Limited", issue_price=400.0)
        p = generate_prediction(session, ipo).prediction
        expected = Decimal("400") * (1 + Decimal(str(p.base_gain_pct)) / Decimal("100"))
        assert abs(p.base_listing_price - expected) <= Decimal("0.01")

    def test_per_lot_profit_is_net_of_charges(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Lot Issuer Limited")
        p = generate_prediction(session, ipo).prediction
        if p.base_gain_pct > 0:
            assert p.net_profit_per_lot_inr < p.gross_profit_per_lot_inr
        assert p.charge_assumptions is not None
        assert p.charge_assumptions["rates_as_of"]

    def test_formula_trace_explains_the_point_estimate(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Trace Issuer Limited")
        p = generate_prediction(session, ipo).prediction
        steps = {entry["step"] for entry in p.formula_trace}
        assert "base_gain_pct" in steps
        assert "base_listing_price" in steps

    def test_interval_is_not_a_probability_of_profit(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Caveat Issuer Limited")
        p = generate_prediction(session, ipo).prediction
        text = p.assumptions["interval_interpretation"]
        assert "not the probability of making a profit" in text

    def test_point_estimate_stays_inside_historical_range(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Clipped Issuer Limited", qib=5000.0, peer_pe=400.0)
        outcome = generate_prediction(session, ipo)
        cal = outcome.calibration
        assert outcome.prediction.base_gain_pct <= cal.historical_max + cal.historical_sd + 1e-6


class TestAppendOnly:
    def test_repeat_run_with_same_inputs_reuses_the_row(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Idempotent Issuer Limited")
        moment = dt.datetime(2026, 11, 1, tzinfo=dt.timezone.utc)
        first = generate_prediction(session, ipo, as_of=moment)
        session.commit()
        second = generate_prediction(session, ipo, as_of=moment)
        session.commit()
        assert first.prediction.id == second.prediction.id

    def test_new_evidence_creates_a_new_row(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Evolving Issuer Limited")
        first = generate_prediction(
            session, ipo, as_of=dt.datetime(2026, 11, 1, tzinfo=dt.timezone.utc)
        )
        session.commit()
        from app.sources.ingest import add_subscriptions

        add_subscriptions(
            session,
            ipo,
            [
                {
                    "category": "qib",
                    "observed_at": dt.datetime(2026, 11, 2, tzinfo=dt.timezone.utc).isoformat(),
                    "subscription_times": 99.0,
                    "is_final": True,
                }
            ],
            {"source_type": "exchange_nse"},
        )
        session.commit()
        second = generate_prediction(
            session, ipo, as_of=dt.datetime(2026, 11, 3, tzinfo=dt.timezone.utc)
        )
        session.commit()
        assert second.prediction.id != first.prediction.id
        assert first.prediction.base_gain_pct == session.get(
            type(first.prediction), first.prediction.id
        ).base_gain_pct

    def test_supersede_links_without_rewriting(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Superseded Issuer Limited")
        first = generate_prediction(
            session, ipo, as_of=dt.datetime(2026, 11, 1, tzinfo=dt.timezone.utc)
        ).prediction
        session.commit()
        original_gain = first.base_gain_pct
        second = generate_prediction(
            session, ipo, as_of=dt.datetime(2026, 11, 5, tzinfo=dt.timezone.utc)
        ).prediction
        session.commit()
        supersede(session, first, second)
        session.commit()
        assert first.superseded_by_id == second.id
        assert first.base_gain_pct == original_gain
        assert latest_prediction(session, ipo.id).id == second.id


class TestCalibrationGates:
    def test_below_minimum_history_is_unavailable(self, session):
        seed_history(session, count=10)
        cal = load_calibration(session, "listing_open_gain_pct")
        assert cal.available is False
        assert str(MIN_CALIBRATION_OBSERVATIONS) in cal.unavailable_reason

    def test_mean_mode_until_slope_is_trusted(self, session):
        from app.ml.dataset import build_training_rows

        seed_history(session, count=35)
        rows = build_training_rows(session)
        cal = fit_calibration(rows, "listing_open_gain_pct")
        assert cal.available is True
        assert cal.mode == "historical_mean"
        assert any("slope" in note for note in cal.notes)

    def test_residual_quantiles_come_from_leave_one_out(self, session):
        from app.ml.dataset import build_training_rows

        seed_history(session)
        rows = build_training_rows(session)
        cal = fit_calibration(rows, "listing_open_gain_pct")
        assert cal.residual_quantiles
        assert cal.residual(0.15) < 0 < cal.residual(0.85)

    def test_gmp_variant_reports_its_own_comparison(self, session):
        from app.ml.dataset import build_training_rows

        seed_history(session)
        rows = build_training_rows(session)
        gcal = fit_gmp_calibration(rows, "listing_open_gain_pct")
        if gcal.available:
            assert gcal.loo_mae is not None
            assert gcal.baseline_loo_mae is not None
            assert isinstance(gcal.improves_on_baseline, bool)
        else:
            assert gcal.unavailable_reason

    def test_gmp_is_not_used_unless_it_beats_the_baseline(self, session):
        seed_history(session)
        ipo = make_ipo(session, name="Gmp Issuer Limited", include_gmp=True)
        outcome = generate_prediction(session, ipo)
        if not outcome.prediction.gmp_used:
            assert "gmp_overlay" in outcome.computation.assumptions
        else:
            assert outcome.prediction.gmp_contribution_pct_points is not None
