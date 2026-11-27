from __future__ import annotations

import pytest

from app.scoring.engine import score_ipo
from app.scoring.factors import FACTORS, SEED_WEIGHTS
from tests.conftest import analysis_for, make_ipo


class TestTransparentScoring:
    def test_overall_score_is_bounded(self, session):
        ipo = make_ipo(session)
        result = score_ipo(analysis_for(session, ipo))
        assert 0.0 <= result.overall_score <= 1.0

    def test_every_factor_is_reported_even_when_unavailable(self, session):
        ipo = make_ipo(session, include_subscriptions=False)
        result = score_ipo(analysis_for(session, ipo))
        assert len(result.factors) == len(FACTORS)
        unavailable = [f for f in result.factors if not f.available]
        assert unavailable
        for factor in unavailable:
            assert factor.score is None
            assert factor.weighted_contribution is None
            assert factor.effective_weight == 0.0

    def test_missing_factor_is_not_scored_zero(self, session):
        full = score_ipo(analysis_for(session, make_ipo(session, name="Full Issuer Limited")))
        sparse_ipo = make_ipo(
            session, name="Sparse Issuer Limited", include_subscriptions=False
        )
        sparse = score_ipo(analysis_for(session, sparse_ipo))
        subscription = sparse.factor("subscription_strength")
        assert subscription is not None and subscription.score is None
        assert sparse.overall_score is not None
        assert sparse.overall_score > 0.0
        assert full.confidence_multiplier > sparse.confidence_multiplier

    def test_effective_weights_sum_to_one_over_available_factors(self, session):
        ipo = make_ipo(session, include_subscriptions=False)
        result = score_ipo(analysis_for(session, ipo))
        total = sum(f.effective_weight for f in result.factors)
        assert total == pytest.approx(1.0, abs=1e-9)

    def test_weighted_contributions_sum_to_the_overall_score(self, session):
        ipo = make_ipo(session)
        result = score_ipo(analysis_for(session, ipo))
        total = sum(f.weighted_contribution for f in result.available_factors)
        assert total == pytest.approx(result.overall_score, abs=1e-9)

    def test_confidence_multiplier_reflects_covered_weight(self, session):
        ipo = make_ipo(session)
        result = score_ipo(analysis_for(session, ipo))
        assert result.confidence_multiplier == pytest.approx(
            result.covered_weight / result.total_weight
        )

    def test_renormalisation_is_noted(self, session):
        ipo = make_ipo(session, include_market=False)
        result = score_ipo(analysis_for(session, ipo))
        assert any("renormalised" in note for note in result.notes)

    def test_result_is_reproducible(self, session):
        ipo = make_ipo(session)
        bundle = analysis_for(session, ipo)
        first = score_ipo(bundle).as_dict()
        second = score_ipo(bundle).as_dict()
        assert first == second

    def test_every_signal_exposes_its_mapping_and_source(self, session):
        ipo = make_ipo(session)
        result = score_ipo(analysis_for(session, ipo))
        for factor in result.factors:
            for signal in factor.signals:
                assert signal.mapping
                assert signal.rationale
                assert "." in signal.source_metric

    def test_seed_weights_sum_to_one(self):
        assert sum(SEED_WEIGHTS.values()) == pytest.approx(1.0)

    def test_better_evidence_scores_higher(self, session):
        strong = make_ipo(session, name="Strong Issuer Limited", qib=120.0, peer_pe=60.0)
        weak = make_ipo(session, name="Weak Issuer Limited", qib=0.8, peer_pe=8.0)
        strong_score = score_ipo(analysis_for(session, strong)).overall_score
        weak_score = score_ipo(analysis_for(session, weak)).overall_score
        assert strong_score > weak_score

    def test_no_evidence_yields_no_score(self, session):
        ipo = make_ipo(
            session,
            include_financials=False,
            include_subscriptions=False,
            include_peers=False,
            include_market=False,
        )
        bundle = analysis_for(session, ipo)
        result = score_ipo(bundle)
        structure = result.factor("structure_and_risks")
        assert structure is not None and structure.available
        assert result.confidence_multiplier < 0.3
