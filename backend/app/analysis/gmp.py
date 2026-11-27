from __future__ import annotations

import datetime as dt
from statistics import mean, pstdev

from app.analysis.common import AnalysisBlock, Finding, metric
from app.analysis.context import IpoContext

GMP_DISCLAIMER = (
    "Grey market premium is unofficial, unregulated and unverifiable. It is a sentiment "
    "indicator only. It is not exchange data, it is not a quoted price, and it is not a "
    "forecast of the listing price."
)
RECENT_WINDOW_HOURS = 48
VOLATILE_CV = 0.35


def analyse_gmp(ctx: IpoContext) -> AnalysisBlock:
    """GMP trend and volatility, kept structurally separate from the core model.

    The returned block is passed to the predictor as an optional overlay. The base
    prediction is computed without it so its contribution can be measured.
    """
    block = AnalysisBlock(name="gmp")
    block.extras["disclaimer"] = GMP_DISCLAIMER
    block.extras["is_unofficial"] = True
    block.extras["observation_count"] = len(ctx.gmp)

    if not ctx.gmp:
        block.missing.append("gmp_observations")
        block.extras["reason"] = "No grey market premium observations recorded."
        return block

    price = ctx.effective_price
    ordered = sorted(ctx.gmp, key=lambda g: g.observed_at)
    latest = ordered[-1]

    pct_series: list[float] = []
    for g in ordered:
        if g.gmp_pct_of_issue_price is not None:
            pct_series.append(g.gmp_pct_of_issue_price)
        elif g.gmp_inr is not None and price:
            pct_series.append(g.gmp_inr / price * 100.0)

    latest_pct = (
        latest.gmp_pct_of_issue_price
        if latest.gmp_pct_of_issue_price is not None
        else (latest.gmp_inr / price * 100.0 if (latest.gmp_inr is not None and price) else None)
    )

    block.add(
        metric(
            "gmp_latest_inr",
            "Latest grey market premium",
            latest.gmp_inr,
            unit="INR",
            formula="latest unofficial quote as recorded",
            inputs={
                "observed_at": latest.observed_at.isoformat(),
                "source_name": latest.source_name,
            },
            note=GMP_DISCLAIMER,
        )
    )
    block.add(
        metric(
            "gmp_latest_pct",
            "Latest grey market premium as a percentage of the issue price",
            latest_pct,
            unit="%",
            formula="gmp_inr / issue_price * 100",
            inputs={"gmp_inr": latest.gmp_inr, "issue_price": price},
            note=GMP_DISCLAIMER,
        )
    )
    block.add(
        metric(
            "gmp_mean_pct",
            "Mean grey market premium across all observations",
            mean(pct_series) if pct_series else None,
            unit="%",
            formula="mean(gmp_pct observations)",
            inputs={"n": len(pct_series)},
        )
    )

    trend = None
    if len(pct_series) >= 2:
        trend = pct_series[-1] - pct_series[0]
    block.add(
        metric(
            "gmp_trend_pct_points",
            "Change in grey market premium from first to latest observation",
            trend,
            unit="pp",
            formula="gmp_pct_latest - gmp_pct_first",
            inputs={
                "gmp_pct_latest": pct_series[-1] if pct_series else None,
                "gmp_pct_first": pct_series[0] if pct_series else None,
            },
        )
    )

    sd = pstdev(pct_series) if len(pct_series) >= 2 else None
    block.add(
        metric(
            "gmp_volatility_pct_points",
            "Standard deviation of the grey market premium",
            sd,
            unit="pp",
            formula="population standard deviation of gmp_pct observations",
            inputs={"n": len(pct_series)},
        )
    )

    cv = None
    if sd is not None and pct_series:
        avg = mean(pct_series)
        if avg != 0:
            cv = abs(sd / avg)
    block.add(
        metric(
            "gmp_coefficient_of_variation",
            "Coefficient of variation of the grey market premium",
            cv,
            formula="stdev(gmp_pct) / abs(mean(gmp_pct))",
            inputs={"stdev": sd, "mean": mean(pct_series) if pct_series else None},
        )
    )

    gmp_price = None
    if price is not None and latest.gmp_inr is not None:
        gmp_price = price + latest.gmp_inr
    block.add(
        metric(
            "gmp_implied_price_inr",
            "Issue price plus the latest grey market premium",
            gmp_price,
            unit="INR",
            formula="issue_price + gmp_inr",
            inputs={"issue_price": price, "gmp_inr": latest.gmp_inr},
            note="This is an unofficial sentiment arithmetic, not a predicted listing price.",
        )
    )

    age_hours = (ctx.as_of - latest.observed_at).total_seconds() / 3600.0
    block.extras["latest_observation_age_hours"] = round(age_hours, 2)
    block.extras["is_recent"] = age_hours <= RECENT_WINDOW_HOURS
    block.extras["sources"] = sorted({g.source_name for g in ordered if g.source_name})
    block.extras["series"] = [
        {
            "observed_at": g.observed_at.isoformat(),
            "gmp_inr": g.gmp_inr,
            "gmp_pct": g.gmp_pct_of_issue_price,
            "source_name": g.source_name,
            "source_url": g.source_url,
            "is_unofficial": True,
        }
        for g in ordered
    ]

    if cv is not None and cv > VOLATILE_CV:
        block.flag(
            Finding(
                key="gmp_unstable",
                title="Grey market premium is unstable",
                detail=f"Coefficient of variation of {cv:.2f} across {len(pct_series)} readings.",
                direction="neutral",
                severity="medium",
                metric_key="gmp_coefficient_of_variation",
                metric_value=cv,
                evidence_kind="analytical",
            )
        )

    if trend is not None and trend <= -5.0:
        block.flag(
            Finding(
                key="gmp_fading",
                title="Grey market premium has faded",
                detail=f"Premium fell {abs(trend):.1f} percentage points since the first reading.",
                direction="opposing",
                severity="medium",
                metric_key="gmp_trend_pct_points",
                metric_value=trend,
            )
        )

    if not block.extras["is_recent"]:
        block.flag(
            Finding(
                key="gmp_stale",
                title="Grey market premium reading is stale",
                detail=f"Latest reading is {age_hours:.0f} hours old.",
                direction="neutral",
                severity="medium",
            )
        )

    if len(block.extras["sources"]) <= 1:
        block.flag(
            Finding(
                key="gmp_single_source",
                title="Grey market premium comes from a single source",
                detail="One unofficial source cannot be cross-checked.",
                direction="neutral",
                severity="medium",
            )
        )
    return block


def gmp_age_hours(ctx: IpoContext) -> float | None:
    latest = ctx.latest_gmp
    if latest is None:
        return None
    return (ctx.as_of - latest.observed_at) / dt.timedelta(hours=1)
