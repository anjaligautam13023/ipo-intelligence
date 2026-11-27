from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

from app.analysis.common import band_score, linear_score

ScoreFn = Callable[[float | None], float | None]

DEFAULT_WEIGHT_SET = "seed-v1"


def _linear(low: float, high: float, *, invert: bool = False) -> ScoreFn:
    def fn(value: float | None) -> float | None:
        return linear_score(value, low, high, invert=invert)

    fn.__doc__ = (
        f"linear from {low} (score {'1' if invert else '0'}) to {high} "
        f"(score {'0' if invert else '1'}), clamped"
    )
    return fn


def _bands(points: Sequence[tuple[float, float]]) -> ScoreFn:
    def fn(value: float | None) -> float | None:
        return band_score(value, points)

    fn.__doc__ = "piecewise linear through " + ", ".join(f"({x}->{y})" for x, y in points)
    return fn


@dataclass(frozen=True)
class Signal:
    """One measurable input to a factor score."""

    key: str
    label: str
    block: str
    metric: str
    weight: float
    scorer: ScoreFn
    rationale: str

    @property
    def mapping(self) -> str:
        return self.scorer.__doc__ or ""


@dataclass(frozen=True)
class Factor:
    key: str
    label: str
    default_weight: float
    signals: tuple[Signal, ...]
    description: str


FACTORS: tuple[Factor, ...] = (
    Factor(
        key="subscription_strength",
        label="Subscription strength",
        default_weight=0.20,
        description=(
            "How heavily the book was bid relative to shares on offer. A multiple is a "
            "demand measure, not a return; it is mapped onto a 0-1 score with diminishing "
            "credit at the top end rather than used as a percentage."
        ),
        signals=(
            Signal(
                "overall_subscription",
                "Overall subscription",
                "subscription",
                "overall_subscription_final_times",
                0.60,
                _bands([(1.0, 0.0), (2.0, 0.25), (5.0, 0.45), (15.0, 0.70), (40.0, 0.90), (80.0, 1.0)]),
                "Undersubscribed issues score zero; credit flattens above roughly 40x because "
                "additional oversubscription adds little information.",
            ),
            Signal(
                "retail_subscription",
                "Retail subscription",
                "subscription",
                "retail_subscription_times",
                0.20,
                _bands([(0.5, 0.0), (1.0, 0.20), (3.0, 0.45), (10.0, 0.70), (30.0, 0.90), (60.0, 1.0)]),
                "Retail participation indicates breadth of interest.",
            ),
            Signal(
                "demand_quality",
                "Demand quality across categories",
                "subscription",
                "demand_quality_index",
                0.20,
                _linear(0.0, 1.0),
                "Blends the categories present, so a book carried by one category scores lower.",
            ),
        ),
    ),
    Factor(
        key="institutional_demand",
        label="Institutional demand",
        default_weight=0.15,
        description=(
            "Weight of qualified institutional bidding, which is the category with the "
            "least discretion to bid without diligence."
        ),
        signals=(
            Signal(
                "qib_subscription",
                "QIB subscription",
                "subscription",
                "qib_subscription_times",
                0.60,
                _bands([(0.0, 0.0), (1.0, 0.10), (2.0, 0.25), (5.0, 0.45), (15.0, 0.70), (40.0, 0.90), (100.0, 1.0)]),
                "A QIB book below 1x is a strong negative signal.",
            ),
            Signal(
                "qib_bid_value_share",
                "QIB share of bid value",
                "subscription",
                "qib_share_of_bid_value_pct",
                0.20,
                _linear(20.0, 80.0),
                "Separates a large institutional book from a nominally high multiple on a "
                "small reserved portion.",
            ),
            Signal(
                "institutional_vs_retail",
                "Institutional versus retail demand",
                "subscription",
                "institutional_to_retail_ratio",
                0.20,
                _bands([(0.1, 0.10), (0.5, 0.30), (1.0, 0.50), (3.0, 0.75), (10.0, 1.0)]),
                "Retail-led books have historically been associated with weaker follow-through, "
                "which the backtest is expected to confirm or refute.",
            ),
        ),
    ),
    Factor(
        key="valuation",
        label="IPO valuation",
        default_weight=0.20,
        description=(
            "Pricing of the issue against defensible listed comparables. Both a steep "
            "premium and an implausible discount reduce the score."
        ),
        signals=(
            Signal(
                "peer_pe_premium",
                "Premium to peer median P/E",
                "valuation",
                "premium_to_peer_pe_pct",
                0.60,
                _bands([(-60.0, 1.0), (-30.0, 0.90), (-15.0, 0.75), (0.0, 0.60), (20.0, 0.40), (50.0, 0.20), (100.0, 0.05)]),
                "A discount leaves room for re-rating; a steep premium removes it.",
            ),
            Signal(
                "peer_upside",
                "Upside to the peer-median implied price",
                "valuation",
                "upside_to_peer_median_pct",
                0.20,
                _linear(-30.0, 60.0),
                "Relative-valuation headroom expressed against the issue price.",
            ),
            Signal(
                "ev_ebitda",
                "EV / EBITDA",
                "valuation",
                "ev_to_ebitda",
                0.20,
                _bands([(5.0, 0.90), (10.0, 0.70), (20.0, 0.45), (35.0, 0.20), (60.0, 0.05)]),
                "Capital-structure-neutral check that does not need positive net profit.",
            ),
        ),
    ),
    Factor(
        key="financial_performance",
        label="Company financial performance",
        default_weight=0.15,
        description="Growth and profitability of the reported fiscal periods.",
        signals=(
            Signal(
                "revenue_growth",
                "Revenue growth",
                "financials",
                "revenue_growth_pct",
                0.30,
                _linear(-10.0, 40.0),
                "Top-line momentum into the issue.",
            ),
            Signal(
                "pat_growth",
                "PAT growth",
                "financials",
                "pat_growth_pct",
                0.30,
                _linear(-20.0, 50.0),
                "Bottom-line momentum into the issue.",
            ),
            Signal(
                "ebitda_margin",
                "EBITDA margin",
                "financials",
                "ebitda_margin_pct",
                0.20,
                _linear(5.0, 30.0),
                "Operating profitability level.",
            ),
            Signal(
                "pat_margin",
                "PAT margin",
                "financials",
                "pat_margin_pct",
                0.20,
                _linear(2.0, 20.0),
                "Net profitability level.",
            ),
        ),
    ),
    Factor(
        key="company_fundamentals",
        label="Company fundamentals",
        default_weight=0.10,
        description="Returns on capital, balance-sheet strength and cash conversion.",
        signals=(
            Signal(
                "roe",
                "Return on equity",
                "financials",
                "roe_pct",
                0.30,
                _linear(5.0, 25.0),
                "Return generated on shareholder funds.",
            ),
            Signal(
                "roce",
                "Return on capital employed",
                "financials",
                "roce_pct",
                0.20,
                _linear(5.0, 25.0),
                "Return on all capital, independent of leverage.",
            ),
            Signal(
                "leverage",
                "Debt to equity",
                "financials",
                "debt_to_equity",
                0.25,
                _linear(0.0, 2.5, invert=True),
                "Lower leverage scores higher; 2.5x and above scores zero.",
            ),
            Signal(
                "cash_conversion",
                "Operating cash flow to PAT",
                "financials",
                "ocf_to_pat",
                0.25,
                _bands([(0.0, 0.05), (0.5, 0.30), (0.8, 0.60), (1.0, 0.80), (1.5, 1.0)]),
                "Profit that does not convert into cash is penalised.",
            ),
        ),
    ),
    Factor(
        key="market_conditions",
        label="Market conditions",
        default_weight=0.15,
        description=(
            "Backdrop at the prediction timestamp. Listing-day outcomes are strongly "
            "conditioned on the market regime the issue lists into."
        ),
        signals=(
            Signal(
                "index_momentum",
                "Nifty 50 trailing one-month return",
                "market",
                "nifty50_return_1m_pct",
                0.30,
                _linear(-6.0, 6.0),
                "Recent index direction.",
            ),
            Signal(
                "volatility",
                "India VIX",
                "market",
                "india_vix",
                0.25,
                _linear(10.0, 30.0, invert=True),
                "High implied volatility widens listing-day outcomes and lowers the score.",
            ),
            Signal(
                "drawdown",
                "Nifty 50 drawdown from the 52-week high",
                "market",
                "nifty_drawdown_from_52w_high_pct",
                0.20,
                _linear(-15.0, 0.0),
                "Depth of the current correction.",
            ),
            Signal(
                "ipo_regime",
                "Recent IPO listing-gain regime",
                "market",
                "trailing_ipo_avg_listing_gain_pct",
                0.25,
                _linear(-5.0, 40.0),
                "Average verified listing gain of recent mainboard issues.",
            ),
        ),
    ),
    Factor(
        key="structure_and_risks",
        label="IPO structure and risks",
        default_weight=0.05,
        description="Who gets the proceeds, how much promoters retain, and the risk load.",
        signals=(
            Signal(
                "ofs_share",
                "Offer for sale share of the issue",
                "structure",
                "ofs_share_pct",
                0.30,
                _linear(20.0, 90.0, invert=True),
                "A heavily OFS-funded issue sends no new capital to the company.",
            ),
            Signal(
                "promoter_retention",
                "Promoter holding after the issue",
                "structure",
                "promoter_holding_post_pct",
                0.20,
                _linear(30.0, 70.0),
                "Retained promoter skin in the game.",
            ),
            Signal(
                "risk_load",
                "Weighted risk load",
                "risk",
                "risk_load",
                0.30,
                _linear(0.0, 20.0, invert=True),
                "More and more severe identified risks lower the score.",
            ),
            Signal(
                "high_severity_risks",
                "Count of high-severity risks",
                "risk",
                "high_severity_risk_count",
                0.20,
                _linear(0.0, 5.0, invert=True),
                "Any high-severity risk materially lowers the score.",
            ),
        ),
    ),
)

FACTOR_BY_KEY = {f.key: f for f in FACTORS}

SEED_WEIGHTS: dict[str, float] = {f.key: f.default_weight for f in FACTORS}

SEED_WEIGHT_RATIONALE: dict[str, str] = {f.key: f.description for f in FACTORS}

SEED_WEIGHT_CAVEAT = (
    "These weights are a starting configuration chosen for plausibility, not an "
    "empirically validated result. They carry empirically_validated = false until a "
    "chronological backtest justifies them."
)
