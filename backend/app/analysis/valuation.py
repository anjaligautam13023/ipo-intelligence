from __future__ import annotations

from statistics import median
from typing import Any, Sequence

from app.analysis.common import AnalysisBlock, Finding, metric, safe_div
from app.analysis.context import IpoContext, PeerReading
from app.core.enums import ValuationVerdict

MIN_COMPARABILITY = 0.5
MIN_PEERS_FOR_MEDIAN = 3
UNDERVALUED_BELOW_PCT = -15.0
OVERVALUED_ABOVE_PCT = 20.0
SANE_PE_RANGE = (0.5, 500.0)


def _percentile(values: Sequence[float], q: float) -> float | None:
    """Linear-interpolation percentile; q in 0..1. Returns None for an empty input."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = q * (len(ordered) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    frac = pos - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


def eligible_peers(ctx: IpoContext) -> tuple[list[PeerReading], list[dict[str, Any]]]:
    """Split peers into those usable for medians and an audit list of exclusions."""
    usable: list[PeerReading] = []
    excluded: list[dict[str, Any]] = []
    for p in ctx.peers:
        if not p.included:
            excluded.append({"name": p.name, "reason": p.exclusion_reason or "marked not included"})
            continue
        if p.comparability_score is None:
            excluded.append(
                {"name": p.name, "reason": "no comparability score recorded, so not defensible"}
            )
            continue
        if p.comparability_score < MIN_COMPARABILITY:
            excluded.append(
                {
                    "name": p.name,
                    "reason": f"comparability score {p.comparability_score:.2f} below "
                    f"{MIN_COMPARABILITY}",
                }
            )
            continue
        usable.append(p)
    return usable, excluded


def analyse_valuation(ctx: IpoContext) -> AnalysisBlock:
    block = AnalysisBlock(name="valuation")
    trace: list[dict[str, Any]] = []
    assumptions: dict[str, Any] = {}

    price = ctx.effective_price
    if price is None:
        block.missing.append("issue_price_or_price_band")
        block.extras["reason"] = "No issue price or price band, so no valuation can be computed."
        block.extras["verdict"] = str(ValuationVerdict.UNDETERMINED)
        block.extras["formula_trace"] = trace
        block.extras["assumptions"] = assumptions
        return block

    if ctx.issue_price is None:
        assumptions["price_basis"] = (
            "Issue price not fixed; the upper end of the price band is used, which is the "
            "conservative choice for gain arithmetic."
        )

    latest = ctx.latest_financials
    shares_post = _resolve_post_issue_shares(ctx, price, trace, assumptions)

    post_mcap = None
    if shares_post is not None:
        post_mcap = price * shares_post
    elif ctx.post_issue_market_cap_inr is not None:
        post_mcap = ctx.post_issue_market_cap_inr
        assumptions["post_issue_market_cap"] = "Taken as reported; share count unavailable."

    block.add(
        metric(
            "post_issue_market_cap_inr",
            "Post-issue market capitalisation",
            post_mcap,
            unit="INR",
            formula="issue_price * shares_outstanding_post_issue",
            inputs={"issue_price": price, "shares_outstanding_post_issue": shares_post},
            places=2,
        )
    )

    pre_mcap = ctx.pre_issue_market_cap_inr
    if pre_mcap is None and post_mcap is not None and ctx.fresh_issue_inr is not None:
        pre_mcap = post_mcap - ctx.fresh_issue_inr
        assumptions["pre_issue_market_cap"] = (
            "Derived as post-issue market capitalisation less the fresh issue amount, which "
            "assumes fresh shares are priced at the issue price."
        )
    block.add(
        metric(
            "pre_issue_market_cap_inr",
            "Pre-issue market capitalisation",
            pre_mcap,
            unit="INR",
            formula="post_issue_market_cap - fresh_issue_amount",
            inputs={"post_issue_market_cap": post_mcap, "fresh_issue_amount": ctx.fresh_issue_inr},
            places=2,
        )
    )

    pat = latest.pat if latest else None
    eps_post = safe_div(pat, shares_post)
    block.add(
        metric(
            "eps_post_issue",
            "EPS on post-issue share count",
            eps_post,
            unit="INR",
            formula="pat_latest_fy / shares_outstanding_post_issue",
            inputs={
                "pat_latest_fy": pat,
                "shares_outstanding_post_issue": shares_post,
                "fiscal_year": latest.fiscal_year if latest else None,
            },
        )
    )
    if eps_post is not None:
        trace.append(
            {
                "step": "eps_post_issue",
                "expression": "pat / shares_post",
                "values": {"pat": pat, "shares_post": shares_post},
                "result": eps_post,
            }
        )

    post_pe = None
    if eps_post is not None and eps_post > 0:
        post_pe = price / eps_post
    elif pat is not None and pat <= 0:
        assumptions["post_issue_pe"] = (
            "Not computed: the company did not report a positive profit in the latest year, "
            "so a price-to-earnings multiple is undefined."
        )
    block.add(
        metric(
            "post_issue_pe",
            "Post-issue P/E",
            post_pe,
            unit="x",
            formula="issue_price / eps_post_issue",
            inputs={"issue_price": price, "eps_post_issue": eps_post},
            note=assumptions.get("post_issue_pe"),
        )
    )
    if post_pe is not None:
        trace.append(
            {
                "step": "post_issue_pe",
                "expression": "issue_price / eps_post_issue",
                "values": {"issue_price": price, "eps_post_issue": eps_post},
                "result": post_pe,
            }
        )

    pre_eps = latest.eps_diluted if latest and latest.eps_diluted is not None else (
        latest.eps_basic if latest else None
    )
    block.add(
        metric(
            "pre_issue_pe",
            "Pre-issue P/E on reported EPS",
            (price / pre_eps) if (pre_eps is not None and pre_eps > 0) else None,
            unit="x",
            formula="issue_price / reported_eps",
            inputs={"issue_price": price, "reported_eps": pre_eps},
        )
    )

    equity_post = None
    if latest and latest.total_equity is not None and ctx.fresh_issue_inr is not None:
        equity_post = latest.total_equity + ctx.fresh_issue_inr
        assumptions["post_issue_equity"] = (
            "Fresh issue proceeds are added to reported equity at face value of the raise. "
            "Issue expenses are not deducted because they are not available as a field, so "
            "book value is slightly overstated and P/B slightly understated."
        )
    bvps = safe_div(equity_post, shares_post)
    block.add(
        metric(
            "book_value_per_share_post_issue",
            "Book value per share, post issue",
            bvps,
            unit="INR",
            formula="(total_equity + fresh_issue_amount) / shares_outstanding_post_issue",
            inputs={
                "total_equity": latest.total_equity if latest else None,
                "fresh_issue_amount": ctx.fresh_issue_inr,
                "shares_outstanding_post_issue": shares_post,
            },
        )
    )

    pb = (price / bvps) if (bvps is not None and bvps > 0) else None
    block.add(
        metric(
            "price_to_book",
            "Price to book, post issue",
            pb,
            unit="x",
            formula="issue_price / book_value_per_share_post_issue",
            inputs={"issue_price": price, "book_value_per_share_post_issue": bvps},
        )
    )

    net_debt = None
    if latest and latest.total_debt is not None:
        cash = latest.cash_and_equivalents
        net_debt = latest.total_debt - (cash or 0.0)
        if cash is None:
            assumptions["net_debt"] = (
                "Cash and equivalents not available; gross debt is used, which overstates "
                "enterprise value and therefore EV/EBITDA."
            )
    ev = None
    if post_mcap is not None and net_debt is not None:
        ev = post_mcap + net_debt
    block.add(
        metric(
            "enterprise_value_inr",
            "Enterprise value",
            ev,
            unit="INR",
            formula="post_issue_market_cap + total_debt - cash_and_equivalents",
            inputs={
                "post_issue_market_cap": post_mcap,
                "total_debt": latest.total_debt if latest else None,
                "cash_and_equivalents": latest.cash_and_equivalents if latest else None,
            },
            places=2,
        )
    )

    ebitda = latest.ebitda if latest else None
    ev_ebitda = (ev / ebitda) if (ev is not None and ebitda is not None and ebitda > 0) else None
    block.add(
        metric(
            "ev_to_ebitda",
            "EV / EBITDA",
            ev_ebitda,
            unit="x",
            formula="enterprise_value / ebitda_latest_fy",
            inputs={"enterprise_value": ev, "ebitda_latest_fy": ebitda},
        )
    )

    usable, excluded = eligible_peers(ctx)
    block.extras["peers_used"] = [
        {
            "name": p.name,
            "ticker": p.ticker,
            "pe": p.pe,
            "price_to_book": p.price_to_book,
            "ev_to_ebitda": p.ev_to_ebitda,
            "comparability_score": p.comparability_score,
            "comparability_rationale": p.comparability_rationale,
            "as_of_date": p.as_of_date.isoformat() if p.as_of_date else None,
        }
        for p in usable
    ]
    block.extras["peers_excluded"] = excluded

    peer_pes = [p.pe for p in usable if p.pe is not None and SANE_PE_RANGE[0] < p.pe < SANE_PE_RANGE[1]]
    peer_pbs = [p.price_to_book for p in usable if p.price_to_book is not None and p.price_to_book > 0]
    peer_evs = [p.ev_to_ebitda for p in usable if p.ev_to_ebitda is not None and p.ev_to_ebitda > 0]

    enough = len(peer_pes) >= MIN_PEERS_FOR_MEDIAN
    block.extras["peer_count_used"] = len(usable)
    block.extras["peer_pe_count"] = len(peer_pes)
    block.extras["peer_median_basis_sufficient"] = enough
    if not enough:
        assumptions["peer_median"] = (
            f"Only {len(peer_pes)} comparable company P/E values pass the comparability gate; "
            f"{MIN_PEERS_FOR_MEDIAN} are required, so peer medians are reported as unavailable."
        )

    median_pe = median(peer_pes) if enough else None
    block.add(
        metric(
            "peer_median_pe",
            "Peer median P/E",
            median_pe,
            unit="x",
            formula="median of comparable company P/E values passing the comparability gate",
            inputs={"peer_pe_values": peer_pes, "min_peers": MIN_PEERS_FOR_MEDIAN},
            note=assumptions.get("peer_median"),
        )
    )
    block.add(
        metric(
            "peer_median_pb",
            "Peer median P/B",
            median(peer_pbs) if len(peer_pbs) >= MIN_PEERS_FOR_MEDIAN else None,
            unit="x",
            formula="median of comparable company P/B values",
            inputs={"peer_pb_values": peer_pbs},
        )
    )
    block.add(
        metric(
            "peer_median_ev_ebitda",
            "Peer median EV/EBITDA",
            median(peer_evs) if len(peer_evs) >= MIN_PEERS_FOR_MEDIAN else None,
            unit="x",
            formula="median of comparable company EV/EBITDA values",
            inputs={"peer_ev_ebitda_values": peer_evs},
        )
    )

    premium_pe = None
    if post_pe is not None and median_pe is not None and median_pe > 0:
        premium_pe = (post_pe / median_pe - 1.0) * 100.0
        trace.append(
            {
                "step": "premium_to_peer_pe_pct",
                "expression": "(post_issue_pe / peer_median_pe - 1) * 100",
                "values": {"post_issue_pe": post_pe, "peer_median_pe": median_pe},
                "result": premium_pe,
            }
        )
    block.add(
        metric(
            "premium_to_peer_pe_pct",
            "Premium or discount to peer median P/E",
            premium_pe,
            unit="%",
            formula="(post_issue_pe / peer_median_pe - 1) * 100",
            inputs={"post_issue_pe": post_pe, "peer_median_pe": median_pe},
        )
    )

    pb_median = block.get("peer_median_pb")
    block.add(
        metric(
            "premium_to_peer_pb_pct",
            "Premium or discount to peer median P/B",
            ((pb / pb_median - 1.0) * 100.0) if (pb is not None and pb_median) else None,
            unit="%",
            formula="(price_to_book / peer_median_pb - 1) * 100",
            inputs={"price_to_book": pb, "peer_median_pb": pb_median},
        )
    )

    fair_low = fair_mid = fair_high = None
    if eps_post is not None and eps_post > 0 and enough:
        p25 = _percentile(peer_pes, 0.25)
        p50 = _percentile(peer_pes, 0.50)
        p75 = _percentile(peer_pes, 0.75)
        fair_low = p25 * eps_post if p25 else None
        fair_mid = p50 * eps_post if p50 else None
        fair_high = p75 * eps_post if p75 else None
        trace.append(
            {
                "step": "implied_fair_price_band",
                "expression": "peer_pe_percentile * eps_post_issue",
                "values": {"p25": p25, "p50": p50, "p75": p75, "eps_post_issue": eps_post},
                "result": {"low": fair_low, "mid": fair_mid, "high": fair_high},
            }
        )
    for key, label, value in (
        ("implied_fair_price_low", "Implied fair price at peer 25th percentile P/E", fair_low),
        ("implied_fair_price_mid", "Implied fair price at peer median P/E", fair_mid),
        ("implied_fair_price_high", "Implied fair price at peer 75th percentile P/E", fair_high),
    ):
        block.add(
            metric(
                key,
                label,
                value,
                unit="INR",
                formula="peer_pe_percentile * eps_post_issue",
                inputs={"eps_post_issue": eps_post},
            )
        )

    block.add(
        metric(
            "upside_to_peer_median_pct",
            "Upside from issue price to the peer-median implied price",
            ((fair_mid / price - 1.0) * 100.0) if fair_mid else None,
            unit="%",
            formula="(implied_fair_price_mid / issue_price - 1) * 100",
            inputs={"implied_fair_price_mid": fair_mid, "issue_price": price},
            note="A relative-valuation observation, not a listing-gain forecast.",
        )
    )

    verdict, verdict_reason = _verdict(premium_pe, enough)
    block.extras["verdict"] = str(verdict)
    block.extras["verdict_reason"] = verdict_reason
    block.extras["formula_trace"] = trace
    block.extras["assumptions"] = assumptions
    block.extras["basis_fiscal_year"] = latest.fiscal_year if latest else None

    if premium_pe is not None and premium_pe > OVERVALUED_ABOVE_PCT:
        block.flag(
            Finding(
                key="priced_above_peers",
                title="Priced above the peer median",
                detail=f"Post-issue P/E is {premium_pe:.1f}% above the peer median P/E.",
                direction="opposing",
                severity="high" if premium_pe > 50 else "medium",
                metric_key="premium_to_peer_pe_pct",
                metric_value=premium_pe,
            )
        )
    elif premium_pe is not None and premium_pe < UNDERVALUED_BELOW_PCT:
        block.flag(
            Finding(
                key="priced_below_peers",
                title="Priced below the peer median",
                detail=f"Post-issue P/E is {abs(premium_pe):.1f}% below the peer median P/E.",
                direction="supporting",
                severity="low",
                metric_key="premium_to_peer_pe_pct",
                metric_value=premium_pe,
            )
        )

    if not enough:
        block.flag(
            Finding(
                key="no_defensible_peer_set",
                title="No defensible peer set",
                detail=assumptions.get("peer_median", "Peer comparison unavailable."),
                direction="neutral",
                severity="medium",
            )
        )

    if post_pe is None and pat is not None and pat <= 0:
        block.flag(
            Finding(
                key="no_earnings_multiple",
                title="No earnings multiple available",
                detail="The issuer is loss making, so relative valuation rests on P/B and EV/EBITDA.",
                direction="opposing",
                severity="medium",
            )
        )
    return block


def _resolve_post_issue_shares(
    ctx: IpoContext,
    price: float,
    trace: list[dict[str, Any]],
    assumptions: dict[str, Any],
) -> float | None:
    if ctx.shares_outstanding_post_issue:
        return float(ctx.shares_outstanding_post_issue)
    if ctx.post_issue_market_cap_inr is not None and price > 0:
        derived = ctx.post_issue_market_cap_inr / price
        assumptions["shares_outstanding_post_issue"] = (
            "Derived from the reported post-issue market capitalisation divided by the issue "
            "price, because the share count was not available."
        )
        trace.append(
            {
                "step": "shares_outstanding_post_issue",
                "expression": "post_issue_market_cap / issue_price",
                "values": {"post_issue_market_cap": ctx.post_issue_market_cap_inr, "issue_price": price},
                "result": derived,
            }
        )
        return derived
    return None


def _verdict(premium_pe: float | None, enough_peers: bool) -> tuple[ValuationVerdict, str]:
    if premium_pe is None:
        return (
            ValuationVerdict.UNDETERMINED,
            "No defensible peer median P/E, or no positive post-issue EPS, so the issue "
            "cannot be called cheap or expensive on a relative basis.",
        )
    if not enough_peers:
        return ValuationVerdict.UNDETERMINED, "Peer set too small to support a verdict."
    if premium_pe < UNDERVALUED_BELOW_PCT:
        return (
            ValuationVerdict.UNDERVALUED,
            f"Post-issue P/E sits {abs(premium_pe):.1f}% below the peer median, more than the "
            f"{abs(UNDERVALUED_BELOW_PCT):.0f}% discount threshold.",
        )
    if premium_pe > OVERVALUED_ABOVE_PCT:
        return (
            ValuationVerdict.OVERVALUED,
            f"Post-issue P/E sits {premium_pe:.1f}% above the peer median, more than the "
            f"{OVERVALUED_ABOVE_PCT:.0f}% premium threshold.",
        )
    return (
        ValuationVerdict.FAIRLY_VALUED,
        f"Post-issue P/E is within {UNDERVALUED_BELOW_PCT:.0f}% to {OVERVALUED_ABOVE_PCT:.0f}% "
        "of the peer median.",
    )
