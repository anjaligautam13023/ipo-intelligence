from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from statistics import median
from typing import Any, Iterable, Sequence

Number = float | int | Decimal


def to_float(value: Number | None) -> float | None:
    """Normalise Decimal/int/float/None to float|None without inventing a default."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        value = float(value)
    value = float(value)
    if math.isnan(value) or math.isinf(value):
        return None
    return value


def safe_div(numerator: Number | None, denominator: Number | None) -> float | None:
    """Division that returns None instead of raising or substituting zero."""
    n, d = to_float(numerator), to_float(denominator)
    if n is None or d is None or d == 0.0:
        return None
    return n / d


def pct_change(new: Number | None, old: Number | None) -> float | None:
    """Percentage change. Undefined when the base is zero or negative.

    A growth rate measured off a negative base is not interpretable, so it is
    reported as unavailable rather than as a misleading signed percentage.
    """
    n, o = to_float(new), to_float(old)
    if n is None or o is None or o <= 0.0:
        return None
    return (n - o) / o * 100.0


def cagr_pct(latest: Number | None, earliest: Number | None, years: float) -> float | None:
    l, e = to_float(latest), to_float(earliest)
    if l is None or e is None or e <= 0.0 or l <= 0.0 or years <= 0:
        return None
    return ((l / e) ** (1.0 / years) - 1.0) * 100.0


def ratio_pct(part: Number | None, whole: Number | None) -> float | None:
    v = safe_div(part, whole)
    return None if v is None else v * 100.0


def rnd(value: float | None, places: int = 4) -> float | None:
    return None if value is None else round(value, places)


def median_of(values: Iterable[Number | None]) -> float | None:
    clean = [to_float(v) for v in values]
    clean = [v for v in clean if v is not None]
    return median(clean) if clean else None


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def linear_score(
    value: float | None, low: float, high: float, *, invert: bool = False
) -> float | None:
    """Map `value` onto 0..1 linearly between `low` and `high`, clamped at the ends.

    `low` scores 0 and `high` scores 1 (reversed when `invert` is set). Returns None
    for a missing value so the caller can renormalise weights rather than score a
    missing input as zero.
    """
    if value is None:
        return None
    if high == low:
        return 0.5
    s = clamp((value - low) / (high - low))
    return 1.0 - s if invert else s


def band_score(value: float | None, bands: Sequence[tuple[float, float]]) -> float | None:
    """Piecewise-linear score through explicit (x, score) breakpoints.

    `bands` must be sorted by x ascending. Used where the relationship is not
    monotonic (for example, very low and very high valuations both score poorly).
    """
    if value is None:
        return None
    if not bands:
        return None
    if value <= bands[0][0]:
        return bands[0][1]
    if value >= bands[-1][0]:
        return bands[-1][1]
    for (x0, y0), (x1, y1) in zip(bands, bands[1:]):
        if x0 <= value <= x1:
            if x1 == x0:
                return y1
            t = (value - x0) / (x1 - x0)
            return y0 + t * (y1 - y0)
    return None


@dataclass(frozen=True)
class Metric:
    """A single computed number with the arithmetic that produced it.

    `available=False` means the inputs were missing. The value is then None and
    downstream code must not substitute a default.
    """

    key: str
    label: str
    value: float | None
    unit: str = ""
    formula: str | None = None
    inputs: dict[str, Any] = field(default_factory=dict)
    note: str | None = None
    source_refs: list[int] = field(default_factory=list)

    @property
    def available(self) -> bool:
        return self.value is not None

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "value": self.value,
            "unit": self.unit,
            "formula": self.formula,
            "inputs": {k: to_float(v) if isinstance(v, (Decimal, int, float)) else v
                       for k, v in self.inputs.items()},
            "available": self.available,
            "note": self.note,
            "source_refs": list(self.source_refs),
        }


def metric(
    key: str,
    label: str,
    value: float | None,
    *,
    unit: str = "",
    formula: str | None = None,
    inputs: dict[str, Any] | None = None,
    note: str | None = None,
    source_refs: list[int] | None = None,
    places: int = 4,
) -> Metric:
    return Metric(
        key=key,
        label=label,
        value=rnd(value, places),
        unit=unit,
        formula=formula,
        inputs=inputs or {},
        note=note,
        source_refs=source_refs or [],
    )


@dataclass
class Finding:
    """A qualitative observation with the number that triggered it."""

    key: str
    title: str
    detail: str
    direction: str  # "supporting" | "opposing" | "neutral"
    severity: str = "medium"
    metric_key: str | None = None
    metric_value: float | None = None
    evidence_kind: str = "analytical"
    source_refs: list[int] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "detail": self.detail,
            "direction": self.direction,
            "severity": self.severity,
            "metric_key": self.metric_key,
            "metric_value": self.metric_value,
            "evidence_kind": self.evidence_kind,
            "source_refs": list(self.source_refs),
        }


@dataclass
class AnalysisBlock:
    """Output of one analysis module: metrics, findings and what was missing."""

    name: str
    metrics: dict[str, Metric] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    extras: dict[str, Any] = field(default_factory=dict)

    def add(self, m: Metric) -> Metric:
        self.metrics[m.key] = m
        if not m.available:
            self.missing.append(m.key)
        return m

    def get(self, key: str) -> float | None:
        m = self.metrics.get(key)
        return m.value if m else None

    def flag(self, finding: Finding) -> None:
        self.findings.append(finding)

    @property
    def completeness(self) -> float:
        if not self.metrics:
            return 0.0
        return sum(1 for m in self.metrics.values() if m.available) / len(self.metrics)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "metrics": {k: m.as_dict() for k, m in self.metrics.items()},
            "findings": [f.as_dict() for f in self.findings],
            "missing": sorted(set(self.missing)),
            "completeness": round(self.completeness, 4),
            "extras": self.extras,
        }
