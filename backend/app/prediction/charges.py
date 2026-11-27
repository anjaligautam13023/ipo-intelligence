from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

PAISE = Decimal("0.01")


def q(value: Decimal) -> Decimal:
    return value.quantize(PAISE, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class ChargeSchedule:
    """Statutory and broker charges applied to a listing-day sell of IPO shares.

    Every rate here is an assumption that the operator must verify against current
    regulation before relying on a net-profit figure. Rates change with budgets and
    exchange circulars; nothing in this file is fetched or validated automatically.
    `rates_as_of` records which regime the defaults were written for.
    """

    rates_as_of: str = "2026-04-01"
    jurisdiction: str = "India, equity delivery segment"

    brokerage_per_order_inr: Decimal = Decimal("0")
    brokerage_pct_of_turnover: Decimal = Decimal("0")
    brokerage_cap_per_order_inr: Decimal = Decimal("20")

    #: Securities Transaction Tax, levied on the sell side for delivery trades.
    stt_sell_pct: Decimal = Decimal("0.1")
    #: Exchange transaction charge on turnover.
    exchange_txn_pct: Decimal = Decimal("0.00297")
    #: SEBI turnover fee on turnover.
    sebi_turnover_pct: Decimal = Decimal("0.0001")
    #: Stamp duty, buy side only.
    stamp_duty_buy_pct: Decimal = Decimal("0.015")
    #: GST on brokerage, exchange and SEBI charges.
    gst_pct: Decimal = Decimal("18")
    #: Depository participant charge per scrip per sell day, before GST.
    dp_charge_per_sell_inr: Decimal = Decimal("13.5")

    #: Short-term capital gains rate on listed equity. Applies to the gain, not turnover.
    stcg_pct: Decimal = Decimal("20")
    apply_capital_gains_tax: bool = True

    notes: tuple[str, ...] = (
        "Applying the issue price as the acquisition cost assumes a full allotment at the "
        "cut-off price with no partial allotment.",
        "Short-term capital gains tax depends on the investor's total income, losses "
        "carried forward and surcharge. The flat rate here is an approximation.",
        "Brokerage defaults to zero, which matches discount brokers that do not charge for "
        "delivery, and is overridden per request where it does not apply.",
    )

    def as_dict(self) -> dict[str, Any]:
        out = {k: (str(v) if isinstance(v, Decimal) else v) for k, v in asdict(self).items()}
        out["notes"] = list(self.notes)
        return out


@dataclass
class ChargeBreakdown:
    buy_value: Decimal
    sell_value: Decimal
    gross_profit: Decimal
    brokerage: Decimal
    stt: Decimal
    exchange_txn: Decimal
    sebi_fee: Decimal
    stamp_duty: Decimal
    gst: Decimal
    dp_charge: Decimal
    total_transaction_costs: Decimal
    profit_before_tax: Decimal
    capital_gains_tax: Decimal
    net_profit: Decimal
    schedule: ChargeSchedule = field(default_factory=ChargeSchedule)
    trace: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "buy_value": str(self.buy_value),
            "sell_value": str(self.sell_value),
            "gross_profit": str(self.gross_profit),
            "brokerage": str(self.brokerage),
            "stt": str(self.stt),
            "exchange_txn": str(self.exchange_txn),
            "sebi_fee": str(self.sebi_fee),
            "stamp_duty": str(self.stamp_duty),
            "gst": str(self.gst),
            "dp_charge": str(self.dp_charge),
            "total_transaction_costs": str(self.total_transaction_costs),
            "profit_before_tax": str(self.profit_before_tax),
            "capital_gains_tax": str(self.capital_gains_tax),
            "net_profit": str(self.net_profit),
            "schedule": self.schedule.as_dict(),
            "trace": self.trace,
        }


def _pct(value: Decimal, rate: Decimal) -> Decimal:
    return value * rate / Decimal("100")


def compute_charges(
    *,
    buy_price: Decimal,
    sell_price: Decimal,
    quantity: int,
    schedule: ChargeSchedule | None = None,
) -> ChargeBreakdown:
    """Transaction costs and tax on buying at `buy_price` and selling at `sell_price`.

    Deterministic Decimal arithmetic throughout, so the same inputs always produce the
    same paise-level result and the trace can be shown to a user.
    """
    s = schedule or ChargeSchedule()
    qty = Decimal(int(quantity))

    buy_value = q(buy_price * qty)
    sell_value = q(sell_price * qty)
    turnover = buy_value + sell_value
    gross_profit = q(sell_value - buy_value)

    per_order = s.brokerage_per_order_inr
    pct_based = _pct(turnover, s.brokerage_pct_of_turnover)
    brokerage_raw = per_order * Decimal("2") + pct_based
    cap = s.brokerage_cap_per_order_inr * Decimal("2")
    brokerage = q(min(brokerage_raw, cap) if s.brokerage_pct_of_turnover > 0 else brokerage_raw)

    stt = q(_pct(sell_value, s.stt_sell_pct))
    exchange_txn = q(_pct(turnover, s.exchange_txn_pct))
    sebi_fee = q(_pct(turnover, s.sebi_turnover_pct))
    stamp_duty = q(_pct(buy_value, s.stamp_duty_buy_pct))
    gst = q(_pct(brokerage + exchange_txn + sebi_fee + s.dp_charge_per_sell_inr, s.gst_pct))
    dp_charge = q(s.dp_charge_per_sell_inr)

    total_costs = q(brokerage + stt + exchange_txn + sebi_fee + stamp_duty + gst + dp_charge)
    profit_before_tax = q(gross_profit - total_costs)

    cg_tax = Decimal("0")
    if s.apply_capital_gains_tax and profit_before_tax > 0:
        cg_tax = q(_pct(profit_before_tax, s.stcg_pct))

    net_profit = q(profit_before_tax - cg_tax)

    trace = [
        {"step": "buy_value", "expression": "buy_price * quantity",
         "values": {"buy_price": str(buy_price), "quantity": int(quantity)}, "result": str(buy_value)},
        {"step": "sell_value", "expression": "sell_price * quantity",
         "values": {"sell_price": str(sell_price), "quantity": int(quantity)}, "result": str(sell_value)},
        {"step": "gross_profit", "expression": "sell_value - buy_value", "values": {},
         "result": str(gross_profit)},
        {"step": "stt", "expression": f"sell_value * {s.stt_sell_pct}%", "values": {},
         "result": str(stt)},
        {"step": "exchange_txn", "expression": f"(buy_value + sell_value) * {s.exchange_txn_pct}%",
         "values": {}, "result": str(exchange_txn)},
        {"step": "sebi_fee", "expression": f"(buy_value + sell_value) * {s.sebi_turnover_pct}%",
         "values": {}, "result": str(sebi_fee)},
        {"step": "stamp_duty", "expression": f"buy_value * {s.stamp_duty_buy_pct}%", "values": {},
         "result": str(stamp_duty)},
        {"step": "gst", "expression": f"(brokerage + exchange_txn + sebi_fee + dp) * {s.gst_pct}%",
         "values": {}, "result": str(gst)},
        {"step": "total_transaction_costs",
         "expression": "brokerage + stt + exchange_txn + sebi_fee + stamp_duty + gst + dp_charge",
         "values": {}, "result": str(total_costs)},
        {"step": "profit_before_tax", "expression": "gross_profit - total_transaction_costs",
         "values": {}, "result": str(profit_before_tax)},
        {"step": "capital_gains_tax",
         "expression": f"max(profit_before_tax, 0) * {s.stcg_pct}%"
         if s.apply_capital_gains_tax else "not applied",
         "values": {}, "result": str(cg_tax)},
        {"step": "net_profit", "expression": "profit_before_tax - capital_gains_tax", "values": {},
         "result": str(net_profit)},
    ]

    return ChargeBreakdown(
        buy_value=buy_value,
        sell_value=sell_value,
        gross_profit=gross_profit,
        brokerage=brokerage,
        stt=stt,
        exchange_txn=exchange_txn,
        sebi_fee=sebi_fee,
        stamp_duty=stamp_duty,
        gst=gst,
        dp_charge=dp_charge,
        total_transaction_costs=total_costs,
        profit_before_tax=profit_before_tax,
        capital_gains_tax=cg_tax,
        net_profit=net_profit,
        schedule=s,
        trace=trace,
    )
