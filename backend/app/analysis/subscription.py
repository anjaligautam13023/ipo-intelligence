from __future__ import annotations

from app.analysis.common import AnalysisBlock, Finding, metric, safe_div
from app.analysis.context import IpoContext, SubscriptionReading
from app.core.enums import InvestorCategory

QIB_STRONG = 10.0
QIB_WEAK = 2.0
RETAIL_HEAVY_RATIO = 1.5
UNDERSUBSCRIBED = 1.0


def _times(reading: SubscriptionReading | None) -> float | None:
    return reading.subscription_times if reading else None


def analyse_subscription(ctx: IpoContext) -> AnalysisBlock:
    """Demand composition and its trajectory.

    Subscription multiples are deliberately kept separate from any gain figure:
    a multiple is a measure of demand for shares, not a percentage return.
    """
    block = AnalysisBlock(name="subscription")

    finals = {
        cat: ctx.final_subscription(cat)
        for cat in (
            InvestorCategory.QIB,
            InvestorCategory.NII,
            InvestorCategory.BNII,
            InvestorCategory.SNII,
            InvestorCategory.RETAIL,
            InvestorCategory.EMPLOYEE,
            InvestorCategory.SHAREHOLDER,
            InvestorCategory.OVERALL,
        )
    }

    block.extras["readings_available"] = len(ctx.subscriptions)
    block.extras["has_final_reading"] = any(s.is_final for s in ctx.subscriptions)
    block.extras["categories_present"] = sorted({s.category for s in ctx.subscriptions})

    if not ctx.subscriptions:
        block.missing.append("subscription_data")
        block.extras["reason"] = (
            "No subscription readings available as of the analysis timestamp. For an "
            "upcoming issue this is expected, not a data failure."
        )
        return block

    for cat, reading in finals.items():
        key = f"{str(cat)}_subscription_times"
        block.add(
            metric(
                key,
                f"{str(cat).upper()} subscription",
                _times(reading),
                unit="x",
                formula="shares_bid_for / shares_offered, as published by the exchange",
                inputs={
                    "shares_bid_for": reading.shares_bid_for if reading else None,
                    "shares_offered": reading.shares_offered if reading else None,
                    "observed_at": reading.observed_at.isoformat() if reading else None,
                    "is_final": reading.is_final if reading else None,
                },
                source_refs=[reading.source_id] if reading and reading.source_id else [],
            )
        )

    qib = _times(finals[InvestorCategory.QIB])
    nii = _times(finals[InvestorCategory.NII])
    if nii is None:
        bnii = _times(finals[InvestorCategory.BNII])
        snii = _times(finals[InvestorCategory.SNII])
        if bnii is not None and snii is not None:
            nii = (bnii + snii) / 2.0
            block.extras["nii_derived_from"] = "mean of bNII and sNII readings"
    retail = _times(finals[InvestorCategory.RETAIL])
    overall = _times(finals[InvestorCategory.OVERALL])

    block.add(
        metric(
            "institutional_to_retail_ratio",
            "QIB demand relative to retail demand",
            safe_div(qib, retail),
            formula="qib_subscription_times / retail_subscription_times",
            inputs={"qib": qib, "retail": retail},
            note="Above 1 means institutions bid more aggressively than retail.",
        )
    )

    block.add(
        metric(
            "nii_to_retail_ratio",
            "NII demand relative to retail demand",
            safe_div(nii, retail),
            formula="nii_subscription_times / retail_subscription_times",
            inputs={"nii": nii, "retail": retail},
        )
    )

    bid_total = sum(
        (finals[c].bid_amount_inr or 0.0)
        for c in (InvestorCategory.QIB, InvestorCategory.NII, InvestorCategory.RETAIL)
        if finals[c] is not None
    )
    qib_bid = finals[InvestorCategory.QIB].bid_amount_inr if finals[InvestorCategory.QIB] else None
    block.add(
        metric(
            "qib_share_of_bid_value_pct",
            "QIB share of total bid value",
            None if (qib_bid is None or bid_total <= 0) else qib_bid / bid_total * 100.0,
            unit="%",
            formula="qib_bid_amount / (qib_bid + nii_bid + retail_bid) * 100",
            inputs={"qib_bid_amount": qib_bid, "bid_total": bid_total or None},
        )
    )

    accel = _acceleration(ctx)
    block.add(
        metric(
            "overall_subscription_day1_times",
            "Overall subscription at end of day 1",
            accel.get("day1"),
            unit="x",
            formula="last overall reading with day_index = 1",
            inputs={"day1": accel.get("day1")},
        )
    )
    block.add(
        metric(
            "overall_subscription_final_times",
            "Overall subscription at close",
            overall,
            unit="x",
            formula="final overall reading published by the exchange",
            inputs={"overall": overall},
        )
    )
    block.add(
        metric(
            "subscription_acceleration",
            "Share of final overall demand that arrived after day 1",
            accel.get("post_day1_share"),
            formula="(overall_final - overall_day1) / overall_final",
            inputs={"overall_day1": accel.get("day1"), "overall_final": overall},
            note="Late demand is typical; a high value only describes the arrival profile.",
        )
    )

    spread = None
    present = [v for v in (qib, nii, retail) if v is not None]
    if len(present) >= 2:
        spread = max(present) / min(present) if min(present) > 0 else None
    block.add(
        metric(
            "category_dispersion",
            "Spread between the strongest and weakest category",
            spread,
            formula="max(category_times) / min(category_times) over QIB, NII, retail",
            inputs={"qib": qib, "nii": nii, "retail": retail},
        )
    )

    quality = _demand_quality(qib, nii, retail)
    block.add(
        metric(
            "demand_quality_index",
            "Demand quality index",
            quality,
            formula="0.5 * qib_component + 0.3 * nii_component + 0.2 * retail_component, each "
            "component = min(times, 50) / 50; computed only over categories present and "
            "renormalised across them",
            inputs={"qib": qib, "nii": nii, "retail": retail},
            note="A 0-1 index over available categories. It is not a gain forecast.",
        )
    )

    _add_findings(block, qib, nii, retail, overall)
    return block


def _acceleration(ctx: IpoContext) -> dict[str, float | None]:
    overall_rows = [
        s
        for s in ctx.subscriptions
        if s.category == str(InvestorCategory.OVERALL) and s.subscription_times is not None
    ]
    if not overall_rows:
        return {"day1": None, "post_day1_share": None}
    day1_rows = [s for s in overall_rows if s.day_index == 1]
    day1 = max(day1_rows, key=lambda s: s.observed_at).subscription_times if day1_rows else None
    final = max(overall_rows, key=lambda s: s.observed_at).subscription_times
    share = None
    if day1 is not None and final is not None and final > 0:
        share = (final - day1) / final
    return {"day1": day1, "post_day1_share": share}


def _demand_quality(qib: float | None, nii: float | None, retail: float | None) -> float | None:
    cap = 50.0
    parts = [(0.5, qib), (0.3, nii), (0.2, retail)]
    present = [(w, v) for w, v in parts if v is not None]
    if not present:
        return None
    weight_sum = sum(w for w, _ in present)
    return sum(w * min(max(v, 0.0), cap) / cap for w, v in present) / weight_sum


def _add_findings(
    block: AnalysisBlock,
    qib: float | None,
    nii: float | None,
    retail: float | None,
    overall: float | None,
) -> None:
    if overall is not None and overall < UNDERSUBSCRIBED:
        block.flag(
            Finding(
                key="undersubscribed",
                title="Issue not fully subscribed",
                detail=f"Overall subscription of {overall:.2f}x.",
                direction="opposing",
                severity="high",
                metric_key="overall_subscription_final_times",
                metric_value=overall,
            )
        )

    if qib is not None:
        if qib >= QIB_STRONG:
            block.flag(
                Finding(
                    key="strong_institutional_demand",
                    title="Strong institutional demand",
                    detail=f"QIB portion subscribed {qib:.2f}x.",
                    direction="supporting",
                    severity="low",
                    metric_key="qib_subscription_times",
                    metric_value=qib,
                )
            )
        elif qib < QIB_WEAK:
            block.flag(
                Finding(
                    key="weak_institutional_demand",
                    title="Weak institutional demand",
                    detail=f"QIB portion subscribed only {qib:.2f}x.",
                    direction="opposing",
                    severity="high",
                    metric_key="qib_subscription_times",
                    metric_value=qib,
                )
            )

    if qib is not None and retail is not None and retail > 0 and qib / retail < 1.0 / RETAIL_HEAVY_RATIO:
        block.flag(
            Finding(
                key="retail_led_demand",
                title="Demand led by retail rather than institutions",
                detail=f"Retail subscribed {retail:.2f}x against QIB {qib:.2f}x.",
                direction="opposing",
                severity="medium",
                metric_key="institutional_to_retail_ratio",
                metric_value=qib / retail,
            )
        )

    if not block.extras.get("has_final_reading"):
        block.flag(
            Finding(
                key="subscription_not_final",
                title="Subscription figures are not final",
                detail="No reading is marked final, so demand may still change.",
                direction="neutral",
                severity="medium",
            )
        )
