from __future__ import annotations

from app.analysis.common import AnalysisBlock, Finding, metric, ratio_pct
from app.analysis.context import IpoContext

OFS_HEAVY_PCT = 70.0
DILUTION_HIGH_PCT = 30.0
PROMOTER_LOW_POST_PCT = 40.0
DEBT_REPAYMENT_KEYWORDS = ("repay", "prepay", "debt", "borrow", "loan")
GENERAL_CORPORATE_KEYWORDS = ("general corporate", "gcp")


def analyse_structure(ctx: IpoContext) -> AnalysisBlock:
    block = AnalysisBlock(name="structure")

    total = ctx.total_issue_size_inr
    fresh = ctx.fresh_issue_inr
    ofs = ctx.ofs_inr

    if total is None and fresh is not None and ofs is not None:
        total = fresh + ofs
        block.extras["total_issue_size_derived"] = "fresh_issue + ofs"

    block.add(
        metric(
            "total_issue_size_inr",
            "Total issue size",
            total,
            unit="INR",
            formula="fresh_issue_amount + offer_for_sale_amount",
            inputs={"fresh_issue_amount": fresh, "offer_for_sale_amount": ofs},
            places=2,
        )
    )

    block.add(
        metric(
            "fresh_issue_share_pct",
            "Fresh issue as a share of the total issue",
            ratio_pct(fresh, total),
            unit="%",
            formula="fresh_issue_amount / total_issue_size * 100",
            inputs={"fresh_issue_amount": fresh, "total_issue_size": total},
            note="Fresh issue proceeds go to the company; OFS proceeds go to selling shareholders.",
        )
    )

    block.add(
        metric(
            "ofs_share_pct",
            "Offer for sale as a share of the total issue",
            ratio_pct(ofs, total),
            unit="%",
            formula="offer_for_sale_amount / total_issue_size * 100",
            inputs={"offer_for_sale_amount": ofs, "total_issue_size": total},
        )
    )

    dilution = None
    if ctx.promoter_holding_pre_pct is not None and ctx.promoter_holding_post_pct is not None:
        dilution = ctx.promoter_holding_pre_pct - ctx.promoter_holding_post_pct
    block.add(
        metric(
            "promoter_stake_reduction_pct_points",
            "Reduction in promoter holding",
            dilution,
            unit="pp",
            formula="promoter_holding_pre - promoter_holding_post",
            inputs={
                "promoter_holding_pre": ctx.promoter_holding_pre_pct,
                "promoter_holding_post": ctx.promoter_holding_post_pct,
            },
        )
    )

    block.add(
        metric(
            "promoter_holding_post_pct",
            "Promoter holding after the issue",
            ctx.promoter_holding_post_pct,
            unit="%",
            formula="as disclosed in the offer document",
            inputs={"value": ctx.promoter_holding_post_pct},
        )
    )

    equity_dilution = None
    if total is not None and ctx.post_issue_market_cap_inr:
        equity_dilution = ratio_pct(total, ctx.post_issue_market_cap_inr)
    block.add(
        metric(
            "issue_share_of_market_cap_pct",
            "Issue size as a share of post-issue market capitalisation",
            equity_dilution,
            unit="%",
            formula="total_issue_size / post_issue_market_cap * 100",
            inputs={
                "total_issue_size": total,
                "post_issue_market_cap": ctx.post_issue_market_cap_inr,
            },
            note="Approximates the free float created by the issue.",
        )
    )

    block.add(
        metric(
            "anchor_share_of_issue_pct",
            "Anchor investor portion as a share of the issue",
            ratio_pct(ctx.anchor_portion_inr, total),
            unit="%",
            formula="anchor_portion / total_issue_size * 100",
            inputs={"anchor_portion": ctx.anchor_portion_inr, "total_issue_size": total},
        )
    )

    block.add(
        metric(
            "lot_value_inr",
            "Value of one lot at the effective price",
            (ctx.lot_size * ctx.effective_price)
            if (ctx.lot_size and ctx.effective_price)
            else None,
            unit="INR",
            formula="lot_size * issue_price",
            inputs={"lot_size": ctx.lot_size, "issue_price": ctx.effective_price},
            places=2,
        )
    )

    objects = [str(o).lower() for o in ctx.objects_of_issue]
    block.extras["objects_of_issue"] = ctx.objects_of_issue
    debt_repay = any(any(k in o for k in DEBT_REPAYMENT_KEYWORDS) for o in objects)
    gcp_only = bool(objects) and all(
        any(k in o for k in GENERAL_CORPORATE_KEYWORDS) for o in objects
    )
    block.extras["proceeds_include_debt_repayment"] = debt_repay if objects else None
    block.extras["proceeds_general_corporate_only"] = gcp_only if objects else None

    if not objects:
        block.missing.append("objects_of_issue")

    ofs_pct = block.get("ofs_share_pct")
    if ofs_pct is not None and ofs_pct > OFS_HEAVY_PCT:
        block.flag(
            Finding(
                key="ofs_heavy_issue",
                title="Issue is mostly an offer for sale",
                detail=f"{ofs_pct:.1f}% of the issue is existing shareholders selling down; the "
                "company receives that portion of nothing.",
                direction="opposing",
                severity="medium",
                metric_key="ofs_share_pct",
                metric_value=ofs_pct,
            )
        )

    if ofs_pct is not None and ofs_pct < 25.0:
        block.flag(
            Finding(
                key="fresh_issue_led",
                title="Issue is mostly a fresh raise",
                detail=f"{100.0 - ofs_pct:.1f}% of the issue is fresh capital into the company.",
                direction="supporting",
                severity="low",
                metric_key="fresh_issue_share_pct",
                metric_value=100.0 - ofs_pct,
            )
        )

    if dilution is not None and dilution > DILUTION_HIGH_PCT:
        block.flag(
            Finding(
                key="large_promoter_selldown",
                title="Large reduction in promoter holding",
                detail=f"Promoter holding falls by {dilution:.1f} percentage points.",
                direction="opposing",
                severity="medium",
                metric_key="promoter_stake_reduction_pct_points",
                metric_value=dilution,
            )
        )

    if ctx.promoter_holding_post_pct is not None and ctx.promoter_holding_post_pct < PROMOTER_LOW_POST_PCT:
        block.flag(
            Finding(
                key="low_promoter_holding_post_issue",
                title="Low promoter holding after the issue",
                detail=f"Promoters retain {ctx.promoter_holding_post_pct:.1f}%.",
                direction="opposing",
                severity="low",
                metric_key="promoter_holding_post_pct",
                metric_value=ctx.promoter_holding_post_pct,
            )
        )

    if gcp_only:
        block.flag(
            Finding(
                key="vague_use_of_proceeds",
                title="Proceeds earmarked only for general corporate purposes",
                detail="No specific project or repayment is named among the objects of the issue.",
                direction="opposing",
                severity="medium",
            )
        )
    elif debt_repay:
        block.flag(
            Finding(
                key="proceeds_repay_debt",
                title="Part of the proceeds repays borrowings",
                detail="Deleveraging reduces finance cost but adds no new operating capacity.",
                direction="neutral",
                severity="low",
            )
        )

    return block
