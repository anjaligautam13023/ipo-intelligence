from __future__ import annotations

from app.analysis.common import AnalysisBlock, Finding, metric
from app.analysis.context import IpoContext
from app.core.enums import RiskEvidenceKind, RiskSeverity

SEVERITY_WEIGHT = {
    str(RiskSeverity.LOW): 1.0,
    str(RiskSeverity.MEDIUM): 2.0,
    str(RiskSeverity.HIGH): 4.0,
}
MAX_RISK_LOAD = 20.0


def analyse_risk(
    ctx: IpoContext,
    *,
    derived_findings: list[Finding] | None = None,
) -> AnalysisBlock:
    """Combine risk factors recorded from documents with findings derived here.

    A recorded factor keeps its own `evidence_kind`, so a litigation disclosure
    extracted from an RHP is never shown with the same standing as a ratio-based
    observation computed by this platform.
    """
    block = AnalysisBlock(name="risk")

    sourced = [r for r in ctx.risks if r.evidence_kind == str(RiskEvidenceKind.SOURCED)]
    analytical = [r for r in ctx.risks if r.evidence_kind != str(RiskEvidenceKind.SOURCED)]

    items: list[dict] = []
    for r in ctx.risks:
        items.append(
            {
                "category": r.category,
                "title": r.title,
                "description": r.description,
                "severity": r.severity,
                "evidence_kind": r.evidence_kind,
                "metric_name": r.metric_name,
                "metric_value": r.metric_value,
                "source_ref": r.source_id,
                "origin": "recorded",
            }
        )

    for f in derived_findings or []:
        if f.direction != "opposing":
            continue
        items.append(
            {
                "category": "derived",
                "title": f.title,
                "description": f.detail,
                "severity": f.severity,
                "evidence_kind": str(RiskEvidenceKind.ANALYTICAL_OBSERVATION),
                "metric_name": f.metric_key,
                "metric_value": f.metric_value,
                "source_ref": None,
                "origin": "analysis_engine",
            }
        )

    block.extras["items"] = items
    block.extras["recorded_count"] = len(ctx.risks)
    block.extras["sourced_count"] = len(sourced)
    block.extras["analytical_count"] = len(analytical) + sum(
        1 for i in items if i["origin"] == "analysis_engine"
    )
    block.extras["categories"] = sorted({i["category"] for i in items})

    load = sum(SEVERITY_WEIGHT.get(str(i["severity"]), 2.0) for i in items)
    block.add(
        metric(
            "risk_load",
            "Weighted count of identified risks",
            load,
            formula="sum(severity_weight) with low=1, medium=2, high=4",
            inputs={"item_count": len(items), "max_considered": MAX_RISK_LOAD},
        )
    )

    block.add(
        metric(
            "high_severity_risk_count",
            "Number of high-severity risks",
            float(sum(1 for i in items if str(i["severity"]) == str(RiskSeverity.HIGH))),
            formula="count(items where severity = high)",
            inputs={"item_count": len(items)},
        )
    )

    block.add(
        metric(
            "sourced_risk_share",
            "Share of risks backed by a document or URL",
            (len(sourced) / len(items)) if items else None,
            formula="sourced_risk_count / total_risk_count",
            inputs={"sourced_risk_count": len(sourced), "total_risk_count": len(items)},
            note="A low share means most risks are this platform's own observations.",
        )
    )

    if not ctx.risks:
        block.missing.append("risk_factor_disclosures")
        block.flag(
            Finding(
                key="no_risk_disclosures_loaded",
                title="No risk factor disclosures loaded",
                detail="The offer document's risk factors have not been ingested, so legal, "
                "regulatory and promoter-background risks are unassessed.",
                direction="neutral",
                severity="medium",
            )
        )

    for i in items:
        if str(i["severity"]) == str(RiskSeverity.HIGH):
            block.flag(
                Finding(
                    key=f"risk_{i['category']}_{abs(hash(i['title'])) % 10**8}",
                    title=i["title"],
                    detail=i["description"] or "",
                    direction="opposing",
                    severity=str(i["severity"]),
                    metric_key=i["metric_name"],
                    metric_value=i["metric_value"],
                    evidence_kind=str(i["evidence_kind"]),
                    source_refs=[i["source_ref"]] if i["source_ref"] else [],
                )
            )
    return block
