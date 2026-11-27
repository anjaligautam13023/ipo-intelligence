from __future__ import annotations

from decimal import Decimal

import pytest

from app.analysis.common import (
    band_score,
    cagr_pct,
    linear_score,
    median_of,
    pct_change,
    ratio_pct,
    safe_div,
)
from app.prediction.charges import ChargeSchedule, compute_charges
from app.prediction.engine import gain_per_share, listing_gain_pct, price_from_gain


class TestListingGainArithmetic:
    def test_basic_formula(self):
        assert listing_gain_pct(Decimal("120"), Decimal("100")) == pytest.approx(20.0)

    def test_negative_gain(self):
        assert listing_gain_pct(Decimal("85"), Decimal("100")) == pytest.approx(-15.0)

    def test_zero_gain(self):
        assert listing_gain_pct(Decimal("100"), Decimal("100")) == pytest.approx(0.0)

    def test_round_trip(self):
        for gain in (-30.0, -0.5, 0.0, 7.25, 112.5):
            price = price_from_gain(gain, Decimal("437.50"))
            assert listing_gain_pct(price, Decimal("437.50")) == pytest.approx(gain, abs=1e-3)

    def test_price_is_rounded_to_paise(self):
        price = price_from_gain(13.3333, Decimal("333.33"))
        assert price == price.quantize(Decimal("0.01"))

    def test_gain_per_share(self):
        assert gain_per_share(Decimal("611.25"), Decimal("500")) == Decimal("111.25")

    @pytest.mark.parametrize("bad", [Decimal("0"), Decimal("-10")])
    def test_non_positive_issue_price_rejected(self, bad):
        with pytest.raises(ValueError):
            listing_gain_pct(Decimal("100"), bad)
        with pytest.raises(ValueError):
            price_from_gain(10.0, bad)

    def test_determinism(self):
        first = price_from_gain(23.456789, Decimal("781.35"))
        second = price_from_gain(23.456789, Decimal("781.35"))
        assert first == second


class TestMissingDataSemantics:
    def test_safe_div_returns_none_not_zero(self):
        assert safe_div(10, None) is None
        assert safe_div(None, 10) is None
        assert safe_div(10, 0) is None

    def test_growth_off_non_positive_base_is_undefined(self):
        assert pct_change(100, 0) is None
        assert pct_change(100, -50) is None
        assert pct_change(120, 100) == pytest.approx(20.0)

    def test_cagr_requires_positive_endpoints(self):
        assert cagr_pct(None, 100, 2) is None
        assert cagr_pct(100, -5, 2) is None
        assert cagr_pct(121, 100, 2) == pytest.approx(10.0, abs=1e-6)

    def test_ratio_pct(self):
        assert ratio_pct(25, 200) == pytest.approx(12.5)
        assert ratio_pct(25, None) is None

    def test_median_ignores_missing(self):
        assert median_of([1, None, 3]) == 2
        assert median_of([None, None]) is None

    def test_scores_are_none_for_missing_inputs(self):
        assert linear_score(None, 0, 10) is None
        assert band_score(None, [(0, 0.0), (1, 1.0)]) is None


class TestScoreMappings:
    def test_linear_score_clamps(self):
        assert linear_score(-5, 0, 10) == 0.0
        assert linear_score(15, 0, 10) == 1.0
        assert linear_score(5, 0, 10) == pytest.approx(0.5)

    def test_inverted_linear_score(self):
        assert linear_score(0, 0, 10, invert=True) == 1.0
        assert linear_score(10, 0, 10, invert=True) == 0.0

    def test_band_score_interpolates(self):
        bands = [(0.0, 0.0), (10.0, 0.5), (20.0, 1.0)]
        assert band_score(5.0, bands) == pytest.approx(0.25)
        assert band_score(15.0, bands) == pytest.approx(0.75)

    def test_band_score_clamps_at_ends(self):
        bands = [(1.0, 0.1), (5.0, 0.9)]
        assert band_score(0.0, bands) == 0.1
        assert band_score(99.0, bands) == 0.9


class TestCharges:
    def test_gross_profit(self):
        breakdown = compute_charges(
            buy_price=Decimal("500"), sell_price=Decimal("600"), quantity=30
        )
        assert breakdown.gross_profit == Decimal("3000.00")

    def test_net_is_below_gross(self):
        breakdown = compute_charges(
            buy_price=Decimal("500"), sell_price=Decimal("600"), quantity=30
        )
        assert breakdown.net_profit < breakdown.gross_profit
        assert breakdown.total_transaction_costs > 0

    def test_stt_is_on_sell_value_only(self):
        breakdown = compute_charges(
            buy_price=Decimal("100"), sell_price=Decimal("200"), quantity=100
        )
        expected = Decimal("200") * 100 * Decimal("0.1") / Decimal("100")
        assert breakdown.stt == expected.quantize(Decimal("0.01"))

    def test_stamp_duty_is_on_buy_value_only(self):
        breakdown = compute_charges(
            buy_price=Decimal("100"), sell_price=Decimal("200"), quantity=100
        )
        expected = Decimal("100") * 100 * Decimal("0.015") / Decimal("100")
        assert breakdown.stamp_duty == expected.quantize(Decimal("0.01"))

    def test_no_capital_gains_tax_on_a_loss(self):
        breakdown = compute_charges(
            buy_price=Decimal("500"), sell_price=Decimal("400"), quantity=30
        )
        assert breakdown.capital_gains_tax == Decimal("0")
        assert breakdown.net_profit < 0

    def test_capital_gains_tax_can_be_disabled(self):
        schedule = ChargeSchedule(apply_capital_gains_tax=False)
        breakdown = compute_charges(
            buy_price=Decimal("500"), sell_price=Decimal("600"), quantity=30, schedule=schedule
        )
        assert breakdown.capital_gains_tax == Decimal("0")
        assert breakdown.net_profit == breakdown.profit_before_tax

    def test_trace_covers_every_component(self):
        breakdown = compute_charges(
            buy_price=Decimal("500"), sell_price=Decimal("600"), quantity=30
        )
        steps = {entry["step"] for entry in breakdown.trace}
        assert {
            "buy_value",
            "sell_value",
            "gross_profit",
            "stt",
            "exchange_txn",
            "sebi_fee",
            "stamp_duty",
            "gst",
            "total_transaction_costs",
            "profit_before_tax",
            "capital_gains_tax",
            "net_profit",
        } <= steps

    def test_components_sum_to_total(self):
        b = compute_charges(buy_price=Decimal("250"), sell_price=Decimal("310"), quantity=60)
        total = b.brokerage + b.stt + b.exchange_txn + b.sebi_fee + b.stamp_duty + b.gst + b.dp_charge
        assert total == b.total_transaction_costs

    def test_schedule_records_its_own_as_of(self):
        schedule = ChargeSchedule()
        assert schedule.rates_as_of
        assert schedule.as_dict()["notes"]

    def test_determinism(self):
        args = {"buy_price": Decimal("333"), "sell_price": Decimal("444"), "quantity": 45}
        assert compute_charges(**args).as_dict() == compute_charges(**args).as_dict()
