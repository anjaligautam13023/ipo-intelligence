from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.context import build_context
from app.analysis.evidence import AnalysisBundle, run_full_analysis
from app.core.enums import IpoStatus, PredictionTarget
from app.core.errors import LeakageDetected
from app.core.logging import get_logger
from app.models import Ipo, IpoActualResult
from app.scoring.engine import ScoringResult, score_ipo
from app.scoring.factors import FACTORS

log = get_logger(__name__)

#: Features the ML pipeline may use. GMP is deliberately excluded; it enters only
#: through the explicitly gated `GMP_FEATURES` list so its effect is measurable.
CORE_FEATURES: tuple[str, ...] = (
    "composite_score",
    "evidence_completeness",
    "qib_subscription_times",
    "nii_to_retail_ratio",
    "retail_subscription_times",
    "overall_subscription_final_times",
    "demand_quality_index",
    "qib_share_of_bid_value_pct",
    "post_issue_pe",
    "premium_to_peer_pe_pct",
    "upside_to_peer_median_pct",
    "price_to_book",
    "ev_to_ebitda",
    "revenue_growth_pct",
    "pat_growth_pct",
    "ebitda_margin_pct",
    "pat_margin_pct",
    "roe_pct",
    "debt_to_equity",
    "ocf_to_pat",
    "ofs_share_pct",
    "promoter_holding_post_pct",
    "log_issue_size",
    "nifty50_return_1m_pct",
    "india_vix",
    "nifty_drawdown_from_52w_high_pct",
    "trailing_ipo_avg_listing_gain_pct",
    "risk_load",
    "high_severity_risk_count",
) + tuple(f"factor_{f.key}" for f in FACTORS)

GMP_FEATURES: tuple[str, ...] = ("gmp_latest_pct", "gmp_trend_pct_points")

TARGETS: tuple[str, ...] = (
    str(PredictionTarget.LISTING_OPEN_GAIN),
    str(PredictionTarget.LISTING_CLOSE_GAIN),
)


def default_as_of(ipo: Ipo) -> dt.datetime:
    """The latest moment at which a pre-listing prediction could honestly be made.

    End of the subscription close date when known, otherwise the day before listing.
    Anything later would let listing-day information into the features.
    """
    if ipo.close_date is not None:
        base = ipo.close_date
    elif ipo.listing_date is not None:
        base = ipo.listing_date - dt.timedelta(days=1)
    elif ipo.open_date is not None:
        base = ipo.open_date
    else:
        raise ValueError(f"IPO {ipo.id} has no date from which an as-of can be derived")
    return dt.datetime.combine(base, dt.time.max, tzinfo=dt.timezone.utc)


@dataclass
class FeatureRow:
    ipo_id: int
    slug: str
    company_name: str
    sector: str | None
    as_of: dt.datetime
    close_date: dt.date | None
    listing_date: dt.date | None
    features: dict[str, float | None]
    gmp_features: dict[str, float | None]
    targets: dict[str, float | None] = field(default_factory=dict)
    segments: dict[str, str] = field(default_factory=dict)
    evidence_completeness: float = 0.0
    composite_score: float | None = None
    max_input_observed_at: dt.datetime | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "ipo_id": self.ipo_id,
            "slug": self.slug,
            "company_name": self.company_name,
            "sector": self.sector,
            "as_of": self.as_of.isoformat(),
            "close_date": self.close_date.isoformat() if self.close_date else None,
            "listing_date": self.listing_date.isoformat() if self.listing_date else None,
            "features": self.features,
            "gmp_features": self.gmp_features,
            "targets": self.targets,
            "segments": self.segments,
            "evidence_completeness": self.evidence_completeness,
            "composite_score": self.composite_score,
        }


def subscription_band(overall: float | None) -> str:
    if overall is None:
        return "unknown"
    if overall < 1:
        return "undersubscribed"
    if overall < 3:
        return "1-3x"
    if overall < 10:
        return "3-10x"
    if overall < 30:
        return "10-30x"
    if overall < 75:
        return "30-75x"
    return "75x+"


def issue_size_band(total_inr: float | None) -> str:
    if total_inr is None:
        return "unknown"
    crore = total_inr / 1e7
    if crore < 500:
        return "under_500cr"
    if crore < 1500:
        return "500_1500cr"
    if crore < 5000:
        return "1500_5000cr"
    return "above_5000cr"


def extract_features(bundle: AnalysisBundle, scoring: ScoringResult) -> dict[str, float | None]:
    m = bundle.metric
    issue_size = bundle.metric("structure", "total_issue_size_inr")
    features: dict[str, float | None] = {
        "composite_score": scoring.overall_score,
        "evidence_completeness": bundle.evidence_completeness,
        "qib_subscription_times": m("subscription", "qib_subscription_times"),
        "nii_to_retail_ratio": m("subscription", "nii_to_retail_ratio"),
        "retail_subscription_times": m("subscription", "retail_subscription_times"),
        "overall_subscription_final_times": m("subscription", "overall_subscription_final_times"),
        "demand_quality_index": m("subscription", "demand_quality_index"),
        "qib_share_of_bid_value_pct": m("subscription", "qib_share_of_bid_value_pct"),
        "post_issue_pe": m("valuation", "post_issue_pe"),
        "premium_to_peer_pe_pct": m("valuation", "premium_to_peer_pe_pct"),
        "upside_to_peer_median_pct": m("valuation", "upside_to_peer_median_pct"),
        "price_to_book": m("valuation", "price_to_book"),
        "ev_to_ebitda": m("valuation", "ev_to_ebitda"),
        "revenue_growth_pct": m("financials", "revenue_growth_pct"),
        "pat_growth_pct": m("financials", "pat_growth_pct"),
        "ebitda_margin_pct": m("financials", "ebitda_margin_pct"),
        "pat_margin_pct": m("financials", "pat_margin_pct"),
        "roe_pct": m("financials", "roe_pct"),
        "debt_to_equity": m("financials", "debt_to_equity"),
        "ocf_to_pat": m("financials", "ocf_to_pat"),
        "ofs_share_pct": m("structure", "ofs_share_pct"),
        "promoter_holding_post_pct": m("structure", "promoter_holding_post_pct"),
        "log_issue_size": math.log(issue_size) if (issue_size and issue_size > 0) else None,
        "nifty50_return_1m_pct": m("market", "nifty50_return_1m_pct"),
        "india_vix": m("market", "india_vix"),
        "nifty_drawdown_from_52w_high_pct": m("market", "nifty_drawdown_from_52w_high_pct"),
        "trailing_ipo_avg_listing_gain_pct": m("market", "trailing_ipo_avg_listing_gain_pct"),
        "risk_load": m("risk", "risk_load"),
        "high_severity_risk_count": m("risk", "high_severity_risk_count"),
    }
    for f in FACTORS:
        fr = scoring.factor(f.key)
        features[f"factor_{f.key}"] = fr.score if fr else None
    return features


def extract_gmp_features(bundle: AnalysisBundle) -> dict[str, float | None]:
    return {
        "gmp_latest_pct": bundle.metric("gmp", "gmp_latest_pct"),
        "gmp_trend_pct_points": bundle.metric("gmp", "gmp_trend_pct_points"),
    }


def build_feature_row(
    session: Session,
    ipo: Ipo,
    as_of: dt.datetime | None = None,
    *,
    enforce_pre_listing: bool = True,
) -> FeatureRow:
    """Build one feature row, refusing any input dated after `as_of`.

    `LeakageDetected` is raised rather than silently dropping the offending input, so
    a mis-dated row fails the build instead of quietly entering training.
    """
    as_of = as_of or default_as_of(ipo)
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=dt.timezone.utc)

    if enforce_pre_listing and ipo.listing_date is not None:
        listing_moment = dt.datetime.combine(
            ipo.listing_date, dt.time.min, tzinfo=dt.timezone.utc
        )
        if as_of >= listing_moment:
            raise LeakageDetected(
                f"as_of {as_of.isoformat()} is on or after the listing date "
                f"{ipo.listing_date.isoformat()} for IPO {ipo.slug}",
                detail={"ipo_id": ipo.id, "as_of": as_of.isoformat()},
            )

    ctx = build_context(session, ipo, as_of)
    max_input = ctx.max_input_observed_at()
    if max_input is not None and max_input > as_of:
        raise LeakageDetected(
            f"Input dated {max_input.isoformat()} is newer than as_of {as_of.isoformat()}",
            detail={"ipo_id": ipo.id, "max_input_observed_at": max_input.isoformat()},
        )

    bundle = run_full_analysis(ctx)
    scoring = score_ipo(bundle)

    row = FeatureRow(
        ipo_id=ipo.id,
        slug=ipo.slug,
        company_name=ipo.company_name,
        sector=ipo.sector,
        as_of=as_of,
        close_date=ipo.close_date,
        listing_date=ipo.listing_date,
        features=extract_features(bundle, scoring),
        gmp_features=extract_gmp_features(bundle),
        evidence_completeness=bundle.evidence_completeness,
        composite_score=scoring.overall_score,
        max_input_observed_at=max_input,
    )
    row.segments = {
        "sector": ipo.sector or "unknown",
        "subscription_band": subscription_band(
            bundle.metric("subscription", "overall_subscription_final_times")
        ),
        "issue_size_band": issue_size_band(bundle.metric("structure", "total_issue_size_inr")),
        "market_regime": str(bundle.blocks["market"].extras.get("market_regime", "unknown")),
    }
    return row


def verified_results(session: Session, before: dt.date | None = None) -> list[IpoActualResult]:
    stmt = select(IpoActualResult).where(IpoActualResult.is_verified.is_(True))
    if before is not None:
        stmt = stmt.where(IpoActualResult.listing_date < before)
    return list(session.scalars(stmt.order_by(IpoActualResult.listing_date.asc())).all())


def build_training_rows(
    session: Session,
    *,
    listed_before: dt.date | None = None,
    min_evidence: float = 0.0,
) -> list[FeatureRow]:
    """Feature rows for every IPO with a verified listing outcome.

    Only verified results are used. An unverified or estimated outcome never becomes a
    training target, which is what keeps the learning loop from training on its own
    guesses.
    """
    rows: list[FeatureRow] = []
    for result in verified_results(session, before=listed_before):
        ipo = session.get(Ipo, result.ipo_id)
        if ipo is None or not ipo.is_mainboard:
            continue
        if str(ipo.status) != str(IpoStatus.LISTED):
            continue
        try:
            row = build_feature_row(session, ipo)
        except (LeakageDetected, ValueError) as exc:
            log.warning("Skipping IPO %s in training set: %s", ipo.slug, exc)
            continue
        if row.evidence_completeness < min_evidence:
            continue
        row.targets = {
            str(PredictionTarget.LISTING_OPEN_GAIN): result.actual_open_gain_pct,
            str(PredictionTarget.LISTING_CLOSE_GAIN): result.actual_close_gain_pct,
        }
        rows.append(row)
    rows.sort(key=lambda r: (r.listing_date or dt.date.min, r.ipo_id))
    return rows


def rows_with_target(rows: Iterable[FeatureRow], target: str) -> list[FeatureRow]:
    return [r for r in rows if r.targets.get(target) is not None]


def fingerprint(rows: Iterable[FeatureRow], target: str) -> str:
    """Stable hash of the dataset, so a training run can be tied to exact inputs."""
    payload = [
        {
            "ipo_id": r.ipo_id,
            "as_of": r.as_of.isoformat(),
            "target": r.targets.get(target),
            "features": {k: r.features.get(k) for k in sorted(r.features)},
        }
        for r in rows
    ]
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()
