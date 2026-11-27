from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.analysis.common import AnalysisBlock, Finding
from app.analysis.context import IpoContext
from app.analysis.financials import analyse_financials
from app.analysis.gmp import analyse_gmp
from app.analysis.market import analyse_market
from app.analysis.risk import analyse_risk
from app.analysis.structure import analyse_structure
from app.analysis.subscription import analyse_subscription
from app.analysis.valuation import analyse_valuation


@dataclass(frozen=True)
class EvidenceItem:
    """One input the platform needs, with how much it matters and where it comes from."""

    key: str
    label: str
    weight: float
    block: str | None
    metric: str | None
    critical: bool = False


#: Weights express how much each input matters to a listing-gain estimate. They are
#: a starting configuration, not an empirically validated result.
EVIDENCE_ITEMS: tuple[EvidenceItem, ...] = (
    EvidenceItem("issue_price", "Issue price or price band", 3.0, None, None, critical=True),
    EvidenceItem("lot_size", "Lot size", 1.0, None, None),
    EvidenceItem("total_issue_size", "Total issue size", 2.0, "structure", "total_issue_size_inr", critical=True),
    EvidenceItem("fresh_vs_ofs", "Fresh issue versus OFS split", 1.0, "structure", "ofs_share_pct"),
    EvidenceItem("promoter_holding", "Promoter holding before and after", 1.0, "structure", "promoter_stake_reduction_pct_points"),
    EvidenceItem("revenue_latest", "Latest-year revenue", 2.0, "financials", "revenue_latest", critical=True),
    EvidenceItem("pat_latest", "Latest-year profit after tax", 2.0, "financials", "pat_latest", critical=True),
    EvidenceItem("pat_growth", "Profit growth", 1.5, "financials", "pat_growth_pct"),
    EvidenceItem("roe", "Return on equity", 1.0, "financials", "roe_pct"),
    EvidenceItem("leverage", "Debt to equity", 1.0, "financials", "debt_to_equity"),
    EvidenceItem("cash_conversion", "Operating cash flow to PAT", 1.0, "financials", "ocf_to_pat"),
    EvidenceItem("post_issue_pe", "Post-issue P/E", 2.5, "valuation", "post_issue_pe", critical=True),
    EvidenceItem("peer_median_pe", "Peer median P/E", 2.5, "valuation", "peer_median_pe", critical=True),
    EvidenceItem("post_issue_market_cap", "Post-issue market capitalisation", 1.5, "valuation", "post_issue_market_cap_inr"),
    EvidenceItem("qib_subscription", "QIB subscription", 3.0, "subscription", "qib_subscription_times", critical=True),
    EvidenceItem("nii_subscription", "NII subscription", 1.5, "subscription", "nii_to_retail_ratio"),
    EvidenceItem("retail_subscription", "Retail subscription", 1.5, "subscription", "retail_subscription_times"),
    EvidenceItem("overall_subscription", "Overall subscription", 2.0, "subscription", "overall_subscription_final_times", critical=True),
    EvidenceItem("market_conditions", "Market conditions snapshot", 2.0, "market", "nifty50_return_1m_pct", critical=True),
    EvidenceItem("market_volatility", "Market volatility", 1.0, "market", "india_vix"),
    EvidenceItem("trailing_ipo_regime", "Recent IPO listing-gain regime", 1.5, "market", "trailing_ipo_avg_listing_gain_pct"),
    EvidenceItem("risk_disclosures", "Risk factor disclosures", 1.0, "risk", "sourced_risk_share"),
)

GMP_ITEM = EvidenceItem("gmp", "Grey market premium (unofficial)", 0.0, "gmp", "gmp_latest_pct")


@dataclass
class AnalysisBundle:
    """All analysis blocks for one IPO at one timestamp, plus evidence accounting."""

    ipo_id: int
    as_of: str
    blocks: dict[str, AnalysisBlock] = field(default_factory=dict)
    evidence_completeness: float = 0.0
    evidence_detail: list[dict[str, Any]] = field(default_factory=list)
    missing_critical: list[str] = field(default_factory=list)
    missing_all: list[str] = field(default_factory=list)

    @property
    def findings(self) -> list[Finding]:
        out: list[Finding] = []
        for name, block in self.blocks.items():
            if name == "gmp":
                continue
            out.extend(block.findings)
        return out

    @property
    def supporting(self) -> list[Finding]:
        return [f for f in self.findings if f.direction == "supporting"]

    @property
    def opposing(self) -> list[Finding]:
        return [f for f in self.findings if f.direction == "opposing"]

    def block(self, name: str) -> AnalysisBlock | None:
        return self.blocks.get(name)

    def metric(self, block: str, key: str) -> float | None:
        b = self.blocks.get(block)
        return b.get(key) if b else None

    def as_dict(self) -> dict[str, Any]:
        return {
            "ipo_id": self.ipo_id,
            "as_of": self.as_of,
            "blocks": {k: v.as_dict() for k, v in self.blocks.items()},
            "evidence_completeness": round(self.evidence_completeness, 4),
            "evidence_detail": self.evidence_detail,
            "missing_critical": self.missing_critical,
            "missing_all": self.missing_all,
            "supporting_factors": [f.as_dict() for f in self.supporting],
            "opposing_factors": [f.as_dict() for f in self.opposing],
        }


def _item_available(item: EvidenceItem, ctx: IpoContext, blocks: dict[str, AnalysisBlock]) -> bool:
    if item.key == "issue_price":
        return ctx.effective_price is not None
    if item.key == "lot_size":
        return bool(ctx.lot_size)
    if item.block is None or item.metric is None:
        return False
    block = blocks.get(item.block)
    if block is None:
        return False
    m = block.metrics.get(item.metric)
    return bool(m and m.available)


def run_full_analysis(ctx: IpoContext) -> AnalysisBundle:
    """Run every analysis module and score how complete the evidence is.

    A missing input reduces completeness. It is never scored as a zero value, and it
    never silently becomes a default.
    """
    financials = analyse_financials(ctx)
    subscription = analyse_subscription(ctx)
    valuation = analyse_valuation(ctx)
    structure = analyse_structure(ctx)
    market = analyse_market(ctx)
    gmp = analyse_gmp(ctx)

    derived = financials.findings + subscription.findings + valuation.findings + structure.findings
    risk = analyse_risk(ctx, derived_findings=derived)

    blocks = {
        "financials": financials,
        "subscription": subscription,
        "valuation": valuation,
        "structure": structure,
        "market": market,
        "gmp": gmp,
        "risk": risk,
    }

    detail: list[dict[str, Any]] = []
    total_weight = 0.0
    have_weight = 0.0
    missing_critical: list[str] = []

    for item in EVIDENCE_ITEMS:
        available = _item_available(item, ctx, blocks)
        total_weight += item.weight
        if available:
            have_weight += item.weight
        elif item.critical:
            missing_critical.append(item.label)
        detail.append(
            {
                "key": item.key,
                "label": item.label,
                "weight": item.weight,
                "available": available,
                "critical": item.critical,
                "block": item.block,
                "metric": item.metric,
            }
        )

    gmp_available = _item_available(GMP_ITEM, ctx, blocks)
    detail.append(
        {
            "key": GMP_ITEM.key,
            "label": GMP_ITEM.label,
            "weight": 0.0,
            "available": gmp_available,
            "critical": False,
            "block": GMP_ITEM.block,
            "metric": GMP_ITEM.metric,
            "note": "Carries zero evidence weight: unofficial data cannot raise confidence.",
        }
    )

    completeness = (have_weight / total_weight) if total_weight else 0.0

    missing_all = sorted(
        {
            f"{name}.{key}"
            for name, block in blocks.items()
            for key in set(block.missing)
        }
    )

    return AnalysisBundle(
        ipo_id=ctx.ipo_id,
        as_of=ctx.as_of.isoformat(),
        blocks=blocks,
        evidence_completeness=completeness,
        evidence_detail=detail,
        missing_critical=missing_critical,
        missing_all=missing_all,
    )
