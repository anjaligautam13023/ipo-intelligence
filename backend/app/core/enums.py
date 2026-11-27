from __future__ import annotations

from enum import Enum


class StrEnum(str, Enum):
    """`enum.StrEnum` backport so the codebase runs on Python 3.10 as well as 3.12.

    `__str__` and `__hash__` are pinned to ``str`` so that members and their plain
    string values are interchangeable as dict keys, set members and JSON payloads.
    """

    __str__ = str.__str__
    __hash__ = str.__hash__  # type: ignore[assignment]

    def __repr__(self) -> str:  # pragma: no cover
        return f"{type(self).__name__}.{self.name}"


class IpoStatus(StrEnum):
    UPCOMING = "upcoming"
    OPEN = "open"
    CLOSED = "closed"
    ALLOTMENT_PENDING = "allotment_pending"
    LISTING_PENDING = "listing_pending"
    LISTED = "listed"
    WITHDRAWN = "withdrawn"


#: Statuses for which a listing-gain prediction is meaningful at all.
OPEN_FOR_PREDICTION: frozenset[str] = frozenset(
    {
        IpoStatus.OPEN.value,
        IpoStatus.CLOSED.value,
        IpoStatus.ALLOTMENT_PENDING.value,
        IpoStatus.LISTING_PENDING.value,
    }
)

TERMINAL_STATUSES: frozenset[str] = frozenset({IpoStatus.LISTED.value, IpoStatus.WITHDRAWN.value})


class Exchange(StrEnum):
    NSE = "NSE"
    BSE = "BSE"
    BOTH = "NSE+BSE"


class InvestorCategory(StrEnum):
    QIB = "qib"
    NII = "nii"
    BNII = "bnii"          # NII bids above INR 10 lakh
    SNII = "snii"          # NII bids between INR 2 and 10 lakh
    RETAIL = "retail"
    EMPLOYEE = "employee"
    SHAREHOLDER = "shareholder"
    OVERALL = "overall"


class SourceType(StrEnum):
    EXCHANGE_NSE = "exchange_nse"
    EXCHANGE_BSE = "exchange_bse"
    SEBI_FILING = "sebi_filing"
    RHP = "rhp"
    DRHP = "drhp"
    COMPANY_FILING = "company_filing"
    REGISTRAR = "registrar"
    LICENSED_PROVIDER = "licensed_provider"
    MANUAL_ENTRY = "manual_entry"
    CSV_IMPORT = "csv_import"
    UNOFFICIAL_GMP = "unofficial_gmp"
    DERIVED = "derived"


#: 1.0 = primary official record, 0.0 = unverifiable hearsay.
TRUST_TIER: dict[str, float] = {
    SourceType.EXCHANGE_NSE.value: 1.0,
    SourceType.EXCHANGE_BSE.value: 1.0,
    SourceType.SEBI_FILING.value: 1.0,
    SourceType.RHP.value: 0.95,
    SourceType.COMPANY_FILING.value: 0.90,
    SourceType.REGISTRAR.value: 0.90,
    SourceType.DRHP.value: 0.80,
    SourceType.LICENSED_PROVIDER.value: 0.80,
    SourceType.CSV_IMPORT.value: 0.60,
    SourceType.MANUAL_ENTRY.value: 0.60,
    SourceType.DERIVED.value: 0.50,
    SourceType.UNOFFICIAL_GMP.value: 0.25,
}

OFFICIAL_SOURCE_TYPES: frozenset[str] = frozenset(
    {
        SourceType.EXCHANGE_NSE.value,
        SourceType.EXCHANGE_BSE.value,
        SourceType.SEBI_FILING.value,
        SourceType.RHP.value,
        SourceType.COMPANY_FILING.value,
        SourceType.REGISTRAR.value,
    }
)

#: Source types that must never be presented as verified exchange data.
UNOFFICIAL_SOURCE_TYPES: frozenset[str] = frozenset({SourceType.UNOFFICIAL_GMP.value})


def trust_tier(source_type: str | SourceType, default: float = 0.3) -> float:
    return TRUST_TIER.get(str(source_type), default)


class VerificationStatus(StrEnum):
    VERIFIED = "verified"          # cross-checked against an official primary source
    REPORTED = "reported"          # single credible source, not cross-checked
    UNVERIFIED = "unverified"      # unofficial or user-supplied
    DISPUTED = "disputed"          # two sources disagree
    UNAVAILABLE = "unavailable"    # explicitly known to be missing


class Scenario(StrEnum):
    BEARISH = "bearish"
    BASE = "base"
    BULLISH = "bullish"


class PredictionTarget(StrEnum):
    LISTING_OPEN_GAIN = "listing_open_gain_pct"
    LISTING_CLOSE_GAIN = "listing_close_gain_pct"


class ModelKind(StrEnum):
    TRANSPARENT_SCORING = "transparent_scoring"
    HISTORICAL_BASELINE = "historical_baseline"
    LINEAR = "linear"
    RIDGE = "ridge"
    RANDOM_FOREST = "random_forest"
    GRADIENT_BOOSTING = "gradient_boosting"
    CATBOOST = "catboost"
    XGBOOST = "xgboost"


ML_MODEL_KINDS: frozenset[str] = frozenset(
    {
        ModelKind.LINEAR.value,
        ModelKind.RIDGE.value,
        ModelKind.RANDOM_FOREST.value,
        ModelKind.GRADIENT_BOOSTING.value,
        ModelKind.CATBOOST.value,
        ModelKind.XGBOOST.value,
    }
)


class ModelStage(StrEnum):
    TRAINED = "trained"
    SHADOW = "shadow"
    PRODUCTION = "production"
    ARCHIVED = "archived"
    REJECTED = "rejected"


class ValuationVerdict(StrEnum):
    UNDERVALUED = "undervalued"
    FAIRLY_VALUED = "fairly_valued"
    OVERVALUED = "overvalued"
    UNDETERMINED = "undetermined"


class RiskSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RiskEvidenceKind(StrEnum):
    SOURCED = "sourced"                     # backed by a document or URL
    ANALYTICAL_OBSERVATION = "analytical"   # derived here, flagged as such


class JobStatus(StrEnum):
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"
    SKIPPED = "skipped"
