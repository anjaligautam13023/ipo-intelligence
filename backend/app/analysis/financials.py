from __future__ import annotations

from app.analysis.common import (
    AnalysisBlock,
    Finding,
    cagr_pct,
    metric,
    pct_change,
    ratio_pct,
    safe_div,
)
from app.analysis.context import FinancialPeriod, IpoContext

NEGATIVE_OCF_SEVERITY = "high"
OCF_TO_PAT_WEAK = 0.6
CUSTOMER_CONCENTRATION_HIGH_PCT = 50.0
TOP_CUSTOMER_HIGH_PCT = 25.0
DEBT_EQUITY_HIGH = 1.5
CURRENT_RATIO_WEAK = 1.0
EXCEPTIONAL_SHARE_OF_PAT_HIGH = 0.25
CONTINGENT_TO_EQUITY_HIGH = 0.5
RELATED_PARTY_TO_REVENUE_HIGH = 0.1


def analyse_financials(ctx: IpoContext) -> AnalysisBlock:
    block = AnalysisBlock(name="financials")
    periods = ctx.financials
    block.extras["periods_available"] = len(periods)
    block.extras["fiscal_years"] = [p.fiscal_year for p in periods]

    if not periods:
        block.missing.append("financial_statements")
        block.extras["reason"] = "No financial statement rows available as of the analysis timestamp."
        return block

    latest = periods[-1]
    previous = periods[-2] if len(periods) >= 2 else None
    earliest = periods[0]
    span_years = max(len(periods) - 1, 0)

    block.add(
        metric(
            "revenue_latest",
            f"Revenue ({latest.fiscal_year})",
            latest.revenue,
            unit="INR",
            formula="as reported in the restated financial statements",
            inputs={"revenue": latest.revenue, "fiscal_year": latest.fiscal_year},
            source_refs=[latest.source_id] if latest.source_id else [],
            places=2,
        )
    )
    block.add(
        metric(
            "pat_latest",
            f"Profit after tax ({latest.fiscal_year})",
            latest.pat,
            unit="INR",
            formula="as reported in the restated financial statements",
            inputs={"pat": latest.pat, "fiscal_year": latest.fiscal_year},
            source_refs=[latest.source_id] if latest.source_id else [],
            places=2,
        )
    )

    rev_growth = pct_change(latest.revenue, previous.revenue if previous else None)
    block.add(
        metric(
            "revenue_growth_pct",
            "Revenue growth (latest vs prior FY)",
            rev_growth,
            unit="%",
            formula="(revenue_latest - revenue_prior) / revenue_prior * 100",
            inputs={
                "revenue_latest": latest.revenue,
                "revenue_prior": previous.revenue if previous else None,
                "fy_latest": latest.fiscal_year,
                "fy_prior": previous.fiscal_year if previous else None,
            },
            source_refs=[i for i in (latest.source_id, previous.source_id if previous else None) if i],
        )
    )

    block.add(
        metric(
            "revenue_cagr_pct",
            f"Revenue CAGR over {span_years} year(s)",
            cagr_pct(latest.revenue, earliest.revenue, span_years) if span_years else None,
            unit="%",
            formula="((revenue_latest / revenue_earliest) ** (1 / years) - 1) * 100",
            inputs={
                "revenue_latest": latest.revenue,
                "revenue_earliest": earliest.revenue,
                "years": span_years,
            },
        )
    )

    pat_growth = pct_change(latest.pat, previous.pat if previous else None)
    block.add(
        metric(
            "pat_growth_pct",
            "PAT growth (latest vs prior FY)",
            pat_growth,
            unit="%",
            formula="(pat_latest - pat_prior) / pat_prior * 100",
            inputs={"pat_latest": latest.pat, "pat_prior": previous.pat if previous else None},
            note=None
            if previous is None or (previous.pat or 0) > 0
            else "Prior-year PAT is not positive, so a growth rate is not interpretable.",
        )
    )

    block.add(
        metric(
            "pat_cagr_pct",
            f"PAT CAGR over {span_years} year(s)",
            cagr_pct(latest.pat, earliest.pat, span_years) if span_years else None,
            unit="%",
            formula="((pat_latest / pat_earliest) ** (1 / years) - 1) * 100",
            inputs={"pat_latest": latest.pat, "pat_earliest": earliest.pat, "years": span_years},
        )
    )

    block.add(
        metric(
            "ebitda_growth_pct",
            "EBITDA growth (latest vs prior FY)",
            pct_change(latest.ebitda, previous.ebitda if previous else None),
            unit="%",
            formula="(ebitda_latest - ebitda_prior) / ebitda_prior * 100",
            inputs={
                "ebitda_latest": latest.ebitda,
                "ebitda_prior": previous.ebitda if previous else None,
            },
        )
    )

    block.add(
        metric(
            "ebitda_margin_pct",
            "EBITDA margin (latest FY)",
            ratio_pct(latest.ebitda, latest.revenue),
            unit="%",
            formula="ebitda / revenue * 100",
            inputs={"ebitda": latest.ebitda, "revenue": latest.revenue},
        )
    )

    block.add(
        metric(
            "pat_margin_pct",
            "PAT margin (latest FY)",
            ratio_pct(latest.pat, latest.revenue),
            unit="%",
            formula="pat / revenue * 100",
            inputs={"pat": latest.pat, "revenue": latest.revenue},
        )
    )

    prior_margin = ratio_pct(previous.pat, previous.revenue) if previous else None
    latest_margin = ratio_pct(latest.pat, latest.revenue)
    block.add(
        metric(
            "pat_margin_change_pct_points",
            "PAT margin change vs prior FY",
            None if (prior_margin is None or latest_margin is None) else latest_margin - prior_margin,
            unit="pp",
            formula="pat_margin_latest - pat_margin_prior",
            inputs={"pat_margin_latest": latest_margin, "pat_margin_prior": prior_margin},
        )
    )

    eps = latest.eps_diluted if latest.eps_diluted is not None else latest.eps_basic
    block.add(
        metric(
            "eps_latest",
            "EPS (latest FY, diluted where reported)",
            eps,
            unit="INR",
            formula="reported diluted EPS, else reported basic EPS",
            inputs={"eps_diluted": latest.eps_diluted, "eps_basic": latest.eps_basic},
        )
    )

    roe = ratio_pct(latest.pat, latest.total_equity)
    block.add(
        metric(
            "roe_pct",
            "Return on equity (latest FY)",
            roe,
            unit="%",
            formula="pat / total_equity * 100",
            inputs={"pat": latest.pat, "total_equity": latest.total_equity},
            note="Closing equity is used, not average equity, because interim balances are "
            "not available in offer documents.",
        )
    )

    capital_employed = latest.capital_employed
    if capital_employed is None and latest.total_equity is not None and latest.total_debt is not None:
        capital_employed = latest.total_equity + latest.total_debt
    ebit = latest.ebit
    if ebit is None and latest.ebitda is not None and latest.depreciation is not None:
        ebit = latest.ebitda - latest.depreciation
    block.add(
        metric(
            "roce_pct",
            "Return on capital employed (latest FY)",
            ratio_pct(ebit, capital_employed),
            unit="%",
            formula="ebit / capital_employed * 100, where ebit falls back to "
            "ebitda - depreciation and capital_employed to total_equity + total_debt",
            inputs={
                "ebit": ebit,
                "ebitda": latest.ebitda,
                "depreciation": latest.depreciation,
                "capital_employed": capital_employed,
                "total_equity": latest.total_equity,
                "total_debt": latest.total_debt,
            },
        )
    )

    block.add(
        metric(
            "debt_to_equity",
            "Debt to equity (latest FY)",
            safe_div(latest.total_debt, latest.total_equity),
            formula="total_debt / total_equity",
            inputs={"total_debt": latest.total_debt, "total_equity": latest.total_equity},
        )
    )

    block.add(
        metric(
            "current_ratio",
            "Current ratio (latest FY)",
            safe_div(latest.current_assets, latest.current_liabilities),
            formula="current_assets / current_liabilities",
            inputs={
                "current_assets": latest.current_assets,
                "current_liabilities": latest.current_liabilities,
            },
        )
    )

    block.add(
        metric(
            "operating_cash_flow",
            "Operating cash flow (latest FY)",
            latest.operating_cash_flow,
            unit="INR",
            formula="as reported in the cash flow statement",
            inputs={"operating_cash_flow": latest.operating_cash_flow},
        )
    )

    fcf = None
    if latest.operating_cash_flow is not None and latest.capex is not None:
        fcf = latest.operating_cash_flow - abs(latest.capex)
    block.add(
        metric(
            "free_cash_flow",
            "Free cash flow (latest FY)",
            fcf,
            unit="INR",
            formula="operating_cash_flow - abs(capex)",
            inputs={"operating_cash_flow": latest.operating_cash_flow, "capex": latest.capex},
        )
    )

    ocf_to_pat = safe_div(latest.operating_cash_flow, latest.pat)
    block.add(
        metric(
            "ocf_to_pat",
            "Operating cash flow to PAT (latest FY)",
            ocf_to_pat,
            formula="operating_cash_flow / pat",
            inputs={"operating_cash_flow": latest.operating_cash_flow, "pat": latest.pat},
            note="Below 1.0 means reported profit is not converting into cash.",
        )
    )

    block.add(
        metric(
            "exceptional_share_of_pat",
            "Exceptional items as a share of PAT (latest FY)",
            safe_div(latest.exceptional_items, latest.pat),
            formula="exceptional_items / pat",
            inputs={"exceptional_items": latest.exceptional_items, "pat": latest.pat},
        )
    )

    block.add(
        metric(
            "contingent_liabilities_to_equity",
            "Contingent liabilities to equity (latest FY)",
            safe_div(latest.contingent_liabilities, latest.total_equity),
            formula="contingent_liabilities / total_equity",
            inputs={
                "contingent_liabilities": latest.contingent_liabilities,
                "total_equity": latest.total_equity,
            },
        )
    )

    block.add(
        metric(
            "related_party_to_revenue",
            "Related-party transactions to revenue (latest FY)",
            safe_div(latest.related_party_txn_value, latest.revenue),
            formula="related_party_txn_value / revenue",
            inputs={
                "related_party_txn_value": latest.related_party_txn_value,
                "revenue": latest.revenue,
            },
        )
    )

    block.add(
        metric(
            "top_customer_revenue_share_pct",
            "Largest customer share of revenue",
            latest.top_customer_revenue_share_pct,
            unit="%",
            formula="as disclosed in the offer document",
            inputs={"value": latest.top_customer_revenue_share_pct},
        )
    )

    block.add(
        metric(
            "top5_customer_revenue_share_pct",
            "Top five customers share of revenue",
            latest.top5_customer_revenue_share_pct,
            unit="%",
            formula="as disclosed in the offer document",
            inputs={"value": latest.top5_customer_revenue_share_pct},
        )
    )

    block.add(
        metric(
            "largest_segment_revenue_share_pct",
            "Largest segment share of revenue",
            latest.largest_segment_revenue_share_pct,
            unit="%",
            formula="as disclosed in the offer document",
            inputs={"value": latest.largest_segment_revenue_share_pct},
        )
    )

    _add_findings(block, periods, latest, previous)
    return block


def _add_findings(
    block: AnalysisBlock,
    periods: list[FinancialPeriod],
    latest: FinancialPeriod,
    previous: FinancialPeriod | None,
) -> None:
    if len(periods) < 3:
        block.flag(
            Finding(
                key="short_financial_history",
                title="Fewer than three reported fiscal years",
                detail=f"Only {len(periods)} fiscal period(s) available, so growth trends are weak.",
                direction="opposing",
                severity="medium",
                metric_key="periods_available",
                metric_value=float(len(periods)),
            )
        )

    if latest.pat is not None and latest.pat < 0:
        block.flag(
            Finding(
                key="loss_making",
                title="Loss making in the latest reported year",
                detail=f"PAT of {latest.pat:,.0f} INR in {latest.fiscal_year}.",
                direction="opposing",
                severity="high",
                metric_key="pat_latest",
                metric_value=latest.pat,
            )
        )

    ocf = latest.operating_cash_flow
    if ocf is not None and ocf < 0:
        block.flag(
            Finding(
                key="negative_operating_cash_flow",
                title="Negative operating cash flow",
                detail=f"Operating cash flow of {ocf:,.0f} INR in {latest.fiscal_year}.",
                direction="opposing",
                severity=NEGATIVE_OCF_SEVERITY,
                metric_key="operating_cash_flow",
                metric_value=ocf,
            )
        )

    ocf_to_pat = block.get("ocf_to_pat")
    if ocf_to_pat is not None and 0 <= ocf_to_pat < OCF_TO_PAT_WEAK:
        block.flag(
            Finding(
                key="weak_cash_conversion",
                title="Reported profit is not converting into cash",
                detail=f"Operating cash flow is {ocf_to_pat:.2f}x PAT in {latest.fiscal_year}.",
                direction="opposing",
                severity="high",
                metric_key="ocf_to_pat",
                metric_value=ocf_to_pat,
            )
        )

    de = block.get("debt_to_equity")
    if de is not None and de > DEBT_EQUITY_HIGH:
        block.flag(
            Finding(
                key="high_leverage",
                title="High leverage",
                detail=f"Debt to equity of {de:.2f}x exceeds the {DEBT_EQUITY_HIGH}x threshold.",
                direction="opposing",
                severity="high" if de > 2.5 else "medium",
                metric_key="debt_to_equity",
                metric_value=de,
            )
        )

    if previous is not None:
        prior_de = safe_div(previous.total_debt, previous.total_equity)
        if de is not None and prior_de is not None and de > prior_de * 1.25:
            block.flag(
                Finding(
                    key="rising_debt",
                    title="Leverage rising year on year",
                    detail=f"Debt to equity moved from {prior_de:.2f}x to {de:.2f}x.",
                    direction="opposing",
                    severity="medium",
                    metric_key="debt_to_equity",
                    metric_value=de,
                )
            )

    cr = block.get("current_ratio")
    if cr is not None and cr < CURRENT_RATIO_WEAK:
        block.flag(
            Finding(
                key="weak_liquidity",
                title="Current liabilities exceed current assets",
                detail=f"Current ratio of {cr:.2f}.",
                direction="opposing",
                severity="medium",
                metric_key="current_ratio",
                metric_value=cr,
            )
        )

    exc = block.get("exceptional_share_of_pat")
    if exc is not None and exc > EXCEPTIONAL_SHARE_OF_PAT_HIGH:
        block.flag(
            Finding(
                key="exceptional_profit_dependence",
                title="Profit depends materially on exceptional items",
                detail=f"Exceptional items are {exc * 100:.1f}% of PAT in {latest.fiscal_year}.",
                direction="opposing",
                severity="high",
                metric_key="exceptional_share_of_pat",
                metric_value=exc,
            )
        )

    cl = block.get("contingent_liabilities_to_equity")
    if cl is not None and cl > CONTINGENT_TO_EQUITY_HIGH:
        block.flag(
            Finding(
                key="large_contingent_liabilities",
                title="Large contingent liabilities relative to equity",
                detail=f"Contingent liabilities are {cl * 100:.1f}% of equity.",
                direction="opposing",
                severity="medium",
                metric_key="contingent_liabilities_to_equity",
                metric_value=cl,
            )
        )

    rp = block.get("related_party_to_revenue")
    if rp is not None and rp > RELATED_PARTY_TO_REVENUE_HIGH:
        block.flag(
            Finding(
                key="related_party_concentration",
                title="Material related-party transactions",
                detail=f"Related-party transactions are {rp * 100:.1f}% of revenue.",
                direction="opposing",
                severity="medium",
                metric_key="related_party_to_revenue",
                metric_value=rp,
            )
        )

    top5 = block.get("top5_customer_revenue_share_pct")
    if top5 is not None and top5 > CUSTOMER_CONCENTRATION_HIGH_PCT:
        block.flag(
            Finding(
                key="customer_concentration",
                title="Revenue concentrated in a few customers",
                detail=f"Top five customers account for {top5:.1f}% of revenue.",
                direction="opposing",
                severity="high" if top5 > 70 else "medium",
                metric_key="top5_customer_revenue_share_pct",
                metric_value=top5,
            )
        )

    top1 = block.get("top_customer_revenue_share_pct")
    if top1 is not None and top1 > TOP_CUSTOMER_HIGH_PCT:
        block.flag(
            Finding(
                key="single_customer_dependence",
                title="Dependence on a single customer",
                detail=f"The largest customer accounts for {top1:.1f}% of revenue.",
                direction="opposing",
                severity="high",
                metric_key="top_customer_revenue_share_pct",
                metric_value=top1,
            )
        )

    rev_growth = block.get("revenue_growth_pct")
    if rev_growth is not None and rev_growth >= 20.0:
        block.flag(
            Finding(
                key="strong_revenue_growth",
                title="Strong revenue growth",
                detail=f"Revenue grew {rev_growth:.1f}% in {latest.fiscal_year}.",
                direction="supporting",
                severity="low",
                metric_key="revenue_growth_pct",
                metric_value=rev_growth,
            )
        )

    roe = block.get("roe_pct")
    if roe is not None and roe >= 18.0:
        block.flag(
            Finding(
                key="strong_roe",
                title="High return on equity",
                detail=f"ROE of {roe:.1f}% in {latest.fiscal_year}.",
                direction="supporting",
                severity="low",
                metric_key="roe_pct",
                metric_value=roe,
            )
        )
