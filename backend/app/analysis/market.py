from __future__ import annotations

from app.analysis.common import AnalysisBlock, Finding, metric
from app.analysis.context import IpoContext

VIX_ELEVATED = 18.0
VIX_HIGH = 25.0
DRAWDOWN_CORRECTION_PCT = 7.0
NIFTY_WEAK_1M_PCT = -3.0
NIFTY_STRONG_1M_PCT = 3.0


def analyse_market(ctx: IpoContext) -> AnalysisBlock:
    """Market backdrop as of the analysis timestamp.

    Every figure comes from a dated snapshot row, so re-running an old prediction
    cannot pick up index levels that did not exist yet.
    """
    block = AnalysisBlock(name="market")
    m = ctx.market

    if m is None:
        block.missing.append("market_data")
        block.extras["reason"] = (
            "No market snapshot on or before the analysis timestamp. Market conditions are "
            "treated as unknown rather than neutral."
        )
        return block

    block.extras["as_of_date"] = m.as_of_date.isoformat()
    block.extras["snapshot_lag_days"] = (ctx.as_of.date() - m.as_of_date).days

    block.add(
        metric(
            "nifty50_return_1m_pct",
            "Nifty 50 return over the trailing month",
            m.nifty50_return_1m_pct,
            unit="%",
            formula="(nifty_close / nifty_close_1m_ago - 1) * 100, computed by the market adapter",
            inputs={"nifty50_close": m.nifty50_close},
            source_refs=[m.source_id] if m.source_id else [],
        )
    )
    block.add(
        metric(
            "nifty50_return_3m_pct",
            "Nifty 50 return over the trailing quarter",
            m.nifty50_return_3m_pct,
            unit="%",
            formula="(nifty_close / nifty_close_3m_ago - 1) * 100",
            inputs={"nifty50_close": m.nifty50_close},
        )
    )
    block.add(
        metric(
            "sensex_return_1m_pct",
            "Sensex return over the trailing month",
            m.sensex_return_1m_pct,
            unit="%",
            formula="(sensex_close / sensex_close_1m_ago - 1) * 100",
            inputs={"sensex_close": m.sensex_close},
        )
    )
    block.add(
        metric(
            "sector_index_return_1m_pct",
            f"Sector index return over the trailing month ({m.sector_index_name or 'sector index'})",
            m.sector_index_return_1m_pct,
            unit="%",
            formula="(sector_index_close / sector_index_close_1m_ago - 1) * 100",
            inputs={
                "sector_index_name": m.sector_index_name,
                "sector_index_close": m.sector_index_close,
            },
        )
    )
    block.add(
        metric(
            "india_vix",
            "India VIX",
            m.india_vix,
            formula="as published by NSE",
            inputs={"value": m.india_vix},
        )
    )
    block.add(
        metric(
            "nifty_drawdown_from_52w_high_pct",
            "Nifty 50 drawdown from its 52-week high",
            m.nifty_drawdown_from_52w_high_pct,
            unit="%",
            formula="(nifty_close / nifty_52w_high - 1) * 100",
            inputs={"value": m.nifty_drawdown_from_52w_high_pct},
        )
    )
    block.add(
        metric(
            "realized_volatility_20d_pct",
            "Realised 20-day volatility of the Nifty 50, annualised",
            m.realized_volatility_20d_pct,
            unit="%",
            formula="stdev(daily log returns, 20 sessions) * sqrt(252) * 100",
            inputs={"value": m.realized_volatility_20d_pct},
        )
    )
    block.add(
        metric(
            "trailing_ipo_avg_listing_gain_pct",
            "Average listing gain of mainboard IPOs in the trailing window",
            m.trailing_ipo_avg_listing_gain_pct,
            unit="%",
            formula="mean(actual_open_gain_pct) over verified mainboard listings strictly "
            "before the snapshot date, within the trailing window",
            inputs={
                "window_days": m.trailing_ipo_window_days,
                "sample_size": m.trailing_ipo_sample_size,
            },
            note="Computed from this platform's verified results only; never scraped.",
        )
    )

    regime, reason = _regime(m)
    block.extras["market_regime"] = regime
    block.extras["market_regime_reason"] = reason

    if m.india_vix is not None and m.india_vix >= VIX_HIGH:
        block.flag(
            Finding(
                key="high_volatility",
                title="Volatility is high",
                detail=f"India VIX at {m.india_vix:.1f}, above the {VIX_HIGH:.0f} threshold.",
                direction="opposing",
                severity="high",
                metric_key="india_vix",
                metric_value=m.india_vix,
            )
        )
    elif m.india_vix is not None and m.india_vix >= VIX_ELEVATED:
        block.flag(
            Finding(
                key="elevated_volatility",
                title="Volatility is elevated",
                detail=f"India VIX at {m.india_vix:.1f}.",
                direction="opposing",
                severity="medium",
                metric_key="india_vix",
                metric_value=m.india_vix,
            )
        )

    dd = m.nifty_drawdown_from_52w_high_pct
    if dd is not None and dd <= -DRAWDOWN_CORRECTION_PCT:
        block.flag(
            Finding(
                key="market_in_correction",
                title="Broad market is in a correction",
                detail=f"Nifty 50 is {abs(dd):.1f}% below its 52-week high.",
                direction="opposing",
                severity="high" if dd <= -12 else "medium",
                metric_key="nifty_drawdown_from_52w_high_pct",
                metric_value=dd,
            )
        )

    r1 = m.nifty50_return_1m_pct
    if r1 is not None and r1 <= NIFTY_WEAK_1M_PCT:
        block.flag(
            Finding(
                key="weak_recent_market",
                title="Weak market over the past month",
                detail=f"Nifty 50 returned {r1:.1f}% over the trailing month.",
                direction="opposing",
                severity="medium",
                metric_key="nifty50_return_1m_pct",
                metric_value=r1,
            )
        )
    elif r1 is not None and r1 >= NIFTY_STRONG_1M_PCT:
        block.flag(
            Finding(
                key="strong_recent_market",
                title="Supportive market over the past month",
                detail=f"Nifty 50 returned {r1:.1f}% over the trailing month.",
                direction="supporting",
                severity="low",
                metric_key="nifty50_return_1m_pct",
                metric_value=r1,
            )
        )

    if block.extras["snapshot_lag_days"] > 7:
        block.flag(
            Finding(
                key="stale_market_snapshot",
                title="Market snapshot is stale",
                detail=f"The newest market snapshot is {block.extras['snapshot_lag_days']} days "
                "older than the analysis timestamp.",
                direction="neutral",
                severity="medium",
            )
        )
    return block


def _regime(reading) -> tuple[str, str]:
    """Coarse regime label used only for segmenting model performance."""
    vix = reading.india_vix
    dd = reading.nifty_drawdown_from_52w_high_pct
    r1 = reading.nifty50_return_1m_pct
    if vix is None and dd is None and r1 is None:
        return "unknown", "No market indicators available."
    if (vix is not None and vix >= VIX_HIGH) or (dd is not None and dd <= -12.0):
        return "stressed", "High volatility or a drawdown deeper than 12% from the 52-week high."
    if (dd is not None and dd <= -DRAWDOWN_CORRECTION_PCT) or (
        r1 is not None and r1 <= NIFTY_WEAK_1M_PCT
    ):
        return "weak", "Market in a shallow correction or negative over the trailing month."
    if r1 is not None and r1 >= NIFTY_STRONG_1M_PCT:
        return "strong", "Trailing one-month index return above 3%."
    return "neutral", "Indicators inside their normal ranges."
