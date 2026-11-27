from __future__ import annotations

import datetime as dt

import pytest

from app.analysis.financials import analyse_financials
from app.analysis.gmp import analyse_gmp
from app.analysis.market import analyse_market
from app.analysis.structure import analyse_structure
from app.analysis.subscription import analyse_subscription
from app.analysis.valuation import MIN_PEERS_FOR_MEDIAN, analyse_valuation
from app.core.enums import ValuationVerdict
from tests.conftest import analysis_for, as_of_for, make_ipo, peer_rows

CRORE = 10_000_000


def _ctx(session, ipo):
    from app.analysis.context import build_context

    return build_context(session, ipo, as_of_for(ipo))


class TestFinancials:
    def test_units_are_converted_to_absolute_rupees(self, session):
        ipo = make_ipo(session)
        block = analyse_financials(_ctx(session, ipo))
        revenue = block.get("revenue_latest")
        assert revenue == pytest.approx(1000.0 * CRORE, rel=1e-6)

    def test_growth_and_margins(self, session):
        ipo = make_ipo(session)
        block = analyse_financials(_ctx(session, ipo))
        assert block.get("revenue_growth_pct") == pytest.approx(20.0, abs=0.5)
        assert block.get("pat_margin_pct") == pytest.approx(10.0, abs=0.5)
        assert block.get("debt_to_equity") == pytest.approx(0.5, abs=0.01)
        assert block.get("current_ratio") == pytest.approx(1.8, abs=0.01)

    def test_missing_financials_is_unavailable_not_zero(self, session):
        ipo = make_ipo(session, include_financials=False)
        block = analyse_financials(_ctx(session, ipo))
        assert "financial_statements" in block.missing
        assert block.get("revenue_growth_pct") is None
        assert block.metrics == {}

    def test_every_metric_carries_its_formula(self, session):
        ipo = make_ipo(session)
        block = analyse_financials(_ctx(session, ipo))
        assert block.metrics
        for metric in block.metrics.values():
            assert metric.formula, f"{metric.key} has no formula"

    def test_weak_cash_conversion_is_flagged(self, session):
        ipo = make_ipo(session)
        row = ipo.financials[-1]
        row.operating_cash_flow = row.pat * 0 + 1
        session.flush()
        block = analyse_financials(_ctx(session, ipo))
        keys = {f.key for f in block.findings}
        assert "weak_cash_conversion" in keys

    def test_negative_prior_pat_makes_growth_undefined(self, session):
        ipo = make_ipo(session)
        ipo.financials[-2].pat = -50
        session.flush()
        block = analyse_financials(_ctx(session, ipo))
        assert block.get("pat_growth_pct") is None
        assert block.metrics["pat_growth_pct"].note


class TestSubscription:
    def test_multiples_are_not_percentages(self, session):
        ipo = make_ipo(session, qib=30.0)
        block = analyse_subscription(_ctx(session, ipo))
        assert block.metrics["qib_subscription_times"].unit == "x"
        assert block.get("qib_subscription_times") == pytest.approx(30.0)

    def test_demand_quality_is_bounded(self, session):
        ipo = make_ipo(session, qib=500.0)
        block = analyse_subscription(_ctx(session, ipo))
        assert 0.0 <= block.get("demand_quality_index") <= 1.0

    def test_demand_quality_renormalises_over_present_categories(self, session):
        from app.analysis.subscription import _demand_quality

        only_qib = _demand_quality(50.0, None, None)
        all_max = _demand_quality(50.0, 50.0, 50.0)
        assert only_qib == pytest.approx(all_max)

    def test_undersubscription_is_flagged(self, session):
        ipo = make_ipo(session)
        for row in ipo.subscriptions:
            row.subscription_times = 0.6
        session.flush()
        block = analyse_subscription(_ctx(session, ipo))
        assert "undersubscribed" in {f.key for f in block.findings}

    def test_no_subscription_data_is_not_a_zero_score(self, session):
        ipo = make_ipo(session, include_subscriptions=False)
        block = analyse_subscription(_ctx(session, ipo))
        assert "subscription_data" in block.missing
        assert block.get("overall_subscription_final_times") is None


class TestValuation:
    def test_post_issue_pe(self, session):
        ipo = make_ipo(session, issue_price=500.0, shares_post=100_000_000)
        block = analyse_valuation(_ctx(session, ipo))
        eps = 100.0 * CRORE / 100_000_000
        assert block.get("eps_post_issue") == pytest.approx(eps, rel=1e-3)
        assert block.get("post_issue_pe") == pytest.approx(500.0 / eps, rel=1e-3)

    def test_peer_median_requires_enough_comparables(self, session):
        ipo = make_ipo(session, include_peers=False)
        ipo_payload_peers = peer_rows(count=MIN_PEERS_FOR_MEDIAN - 1)
        from app.sources.ingest import add_peers

        add_peers(session, ipo, ipo_payload_peers, {"source_type": "rhp"})
        session.flush()
        block = analyse_valuation(_ctx(session, ipo))
        assert block.get("peer_median_pe") is None
        assert block.extras["verdict"] == str(ValuationVerdict.UNDETERMINED)

    def test_peer_without_rationale_is_excluded(self, session):
        ipo = make_ipo(session, include_peers=False)
        from app.sources.ingest import add_peers

        add_peers(session, ipo, peer_rows(count=4, with_rationale=False), {"source_type": "rhp"})
        session.flush()
        block = analyse_valuation(_ctx(session, ipo))
        assert block.extras["peer_count_used"] == 0
        assert len(block.extras["peers_excluded"]) == 4
        assert block.get("premium_to_peer_pe_pct") is None

    def test_overvalued_verdict(self, session):
        ipo = make_ipo(session, issue_price=500.0, shares_post=100_000_000, peer_pe=10.0)
        block = analyse_valuation(_ctx(session, ipo))
        assert block.extras["verdict"] == str(ValuationVerdict.OVERVALUED)
        assert block.get("premium_to_peer_pe_pct") > 20.0

    def test_undervalued_verdict(self, session):
        ipo = make_ipo(session, issue_price=500.0, shares_post=100_000_000, peer_pe=80.0)
        block = analyse_valuation(_ctx(session, ipo))
        assert block.extras["verdict"] == str(ValuationVerdict.UNDERVALUED)

    def test_loss_making_issuer_has_no_pe(self, session):
        ipo = make_ipo(session)
        for row in ipo.financials:
            row.pat = -10
        session.flush()
        block = analyse_valuation(_ctx(session, ipo))
        assert block.get("post_issue_pe") is None
        assert "post_issue_pe" in block.extras["assumptions"]

    def test_assumptions_are_recorded_when_a_value_is_derived(self, session):
        ipo = make_ipo(session)
        ipo.shares_outstanding_post_issue = None
        ipo.post_issue_market_cap_inr = 50_000 * CRORE
        session.flush()
        block = analyse_valuation(_ctx(session, ipo))
        assert "shares_outstanding_post_issue" in block.extras["assumptions"]
        assert any(step["step"] == "shares_outstanding_post_issue" for step in block.extras["formula_trace"])

    def test_formula_trace_is_present(self, session):
        ipo = make_ipo(session)
        block = analyse_valuation(_ctx(session, ipo))
        steps = {s["step"] for s in block.extras["formula_trace"]}
        assert "post_issue_pe" in steps
        assert "premium_to_peer_pe_pct" in steps

    def test_no_price_means_no_valuation(self, session):
        ipo = make_ipo(session)
        ipo.issue_price = None
        ipo.price_band_upper = None
        session.flush()
        block = analyse_valuation(_ctx(session, ipo))
        assert "issue_price_or_price_band" in block.missing


class TestStructure:
    def test_ofs_and_fresh_split(self, session):
        ipo = make_ipo(session)
        block = analyse_structure(_ctx(session, ipo))
        assert block.get("ofs_share_pct") == pytest.approx(40.0, abs=0.01)
        assert block.get("fresh_issue_share_pct") == pytest.approx(60.0, abs=0.01)

    def test_ofs_heavy_issue_is_flagged(self, session):
        ipo = make_ipo(session)
        ipo.ofs_inr = 900 * CRORE
        ipo.fresh_issue_inr = 100 * CRORE
        session.flush()
        block = analyse_structure(_ctx(session, ipo))
        assert "ofs_heavy_issue" in {f.key for f in block.findings}

    def test_lot_value(self, session):
        ipo = make_ipo(session, issue_price=500.0)
        block = analyse_structure(_ctx(session, ipo))
        assert block.get("lot_value_inr") == pytest.approx(15000.0)


class TestMarket:
    def test_regime_classification(self, session):
        ipo = make_ipo(session)
        block = analyse_market(_ctx(session, ipo))
        assert block.extras["market_regime"] in {"strong", "neutral", "weak", "stressed"}

    def test_missing_market_data_is_unknown_not_neutral(self, session):
        ipo = make_ipo(session, include_market=False)
        block = analyse_market(_ctx(session, ipo))
        assert "market_data" in block.missing
        assert block.get("india_vix") is None

    def test_high_volatility_is_flagged(self, session):
        ipo = make_ipo(session)
        ipo.market_data[-1].india_vix = 32.0
        session.flush()
        block = analyse_market(_ctx(session, ipo))
        assert "high_volatility" in {f.key for f in block.findings}


class TestGmp:
    def test_gmp_is_always_labelled_unofficial(self, session):
        ipo = make_ipo(session, include_gmp=True)
        block = analyse_gmp(_ctx(session, ipo))
        assert block.extras["is_unofficial"] is True
        assert "unofficial" in block.extras["disclaimer"].lower()
        assert all(entry["is_unofficial"] for entry in block.extras["series"])

    def test_gmp_implied_price_is_not_a_prediction(self, session):
        ipo = make_ipo(session, include_gmp=True)
        block = analyse_gmp(_ctx(session, ipo))
        note = block.metrics["gmp_implied_price_inr"].note or ""
        assert "not a predicted listing price" in note

    def test_gmp_absent_is_reported_missing(self, session):
        ipo = make_ipo(session, include_gmp=False)
        block = analyse_gmp(_ctx(session, ipo))
        assert "gmp_observations" in block.missing

    def test_gmp_carries_zero_evidence_weight(self, session):
        ipo = make_ipo(session, include_gmp=True)
        bundle = analysis_for(session, ipo)
        entry = next(item for item in bundle.evidence_detail if item["key"] == "gmp")
        assert entry["weight"] == 0.0


class TestEvidenceBundle:
    def test_complete_fixture_scores_high_completeness(self, session):
        ipo = make_ipo(session)
        bundle = analysis_for(session, ipo)
        assert bundle.evidence_completeness > 0.8
        assert bundle.missing_critical == []

    def test_sparse_fixture_reports_missing_critical_inputs(self, session):
        ipo = make_ipo(
            session,
            include_financials=False,
            include_subscriptions=False,
            include_peers=False,
            include_market=False,
        )
        bundle = analysis_for(session, ipo)
        assert bundle.evidence_completeness < 0.5
        assert bundle.missing_critical

    def test_as_of_filter_excludes_later_inputs(self, session):
        ipo = make_ipo(session)
        from app.analysis.context import build_context

        early = build_context(
            session,
            ipo,
            dt.datetime.combine(ipo.open_date, dt.time.min, tzinfo=dt.timezone.utc),
        )
        assert early.subscriptions == []
        later = build_context(session, ipo, as_of_for(ipo))
        assert later.subscriptions
