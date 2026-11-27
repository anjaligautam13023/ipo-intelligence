from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.analysis.evidence import AnalysisBundle
from app.scoring.factors import FACTORS, SEED_WEIGHTS, Factor, Signal


@dataclass
class SignalResult:
    key: str
    label: str
    source_metric: str
    raw_value: float | None
    score: float | None
    weight_within_factor: float
    mapping: str
    rationale: str

    @property
    def available(self) -> bool:
        return self.score is not None

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "source_metric": self.source_metric,
            "raw_value": self.raw_value,
            "score": None if self.score is None else round(self.score, 4),
            "weight_within_factor": self.weight_within_factor,
            "mapping": self.mapping,
            "rationale": self.rationale,
            "available": self.available,
        }


@dataclass
class FactorResult:
    key: str
    label: str
    description: str
    configured_weight: float
    effective_weight: float
    score: float | None
    weighted_contribution: float | None
    signals: list[SignalResult] = field(default_factory=list)
    coverage: float = 0.0
    missing_signals: list[str] = field(default_factory=list)

    @property
    def available(self) -> bool:
        return self.score is not None

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "configured_weight": round(self.configured_weight, 6),
            "effective_weight": round(self.effective_weight, 6),
            "score": None if self.score is None else round(self.score, 4),
            "weighted_contribution": None
            if self.weighted_contribution is None
            else round(self.weighted_contribution, 4),
            "coverage": round(self.coverage, 4),
            "missing_signals": self.missing_signals,
            "available": self.available,
            "signals": [s.as_dict() for s in self.signals],
        }


@dataclass
class ScoringResult:
    """Reproducible factor score for one IPO at one timestamp.

    `overall_score` is a 0-1 index over the factors that had data, with the weights of
    unavailable factors renormalised away. `confidence_multiplier` then discounts the
    result for how much of the configured weight was actually covered, so a score
    built on half the evidence is not presented as equal to a complete one.
    """

    weight_set: str
    overall_score: float | None
    confidence_multiplier: float
    covered_weight: float
    total_weight: float
    factors: list[FactorResult] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def available_factors(self) -> list[FactorResult]:
        return [f for f in self.factors if f.available]

    def factor(self, key: str) -> FactorResult | None:
        for f in self.factors:
            if f.key == key:
                return f
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            "weight_set": self.weight_set,
            "overall_score": None if self.overall_score is None else round(self.overall_score, 4),
            "confidence_multiplier": round(self.confidence_multiplier, 4),
            "covered_weight": round(self.covered_weight, 4),
            "total_weight": round(self.total_weight, 4),
            "factors": [f.as_dict() for f in self.factors],
            "notes": self.notes,
        }


def _score_signal(signal: Signal, bundle: AnalysisBundle) -> SignalResult:
    raw = bundle.metric(signal.block, signal.metric)
    return SignalResult(
        key=signal.key,
        label=signal.label,
        source_metric=f"{signal.block}.{signal.metric}",
        raw_value=raw,
        score=signal.scorer(raw),
        weight_within_factor=signal.weight,
        mapping=signal.mapping,
        rationale=signal.rationale,
    )


def _score_factor(factor: Factor, bundle: AnalysisBundle, weight: float) -> FactorResult:
    signals = [_score_signal(s, bundle) for s in factor.signals]
    present = [s for s in signals if s.available]
    total_signal_weight = sum(s.weight_within_factor for s in signals)
    present_weight = sum(s.weight_within_factor for s in present)

    score = None
    if present:
        score = sum(s.weight_within_factor * s.score for s in present) / present_weight

    return FactorResult(
        key=factor.key,
        label=factor.label,
        description=factor.description,
        configured_weight=weight,
        effective_weight=0.0,
        score=score,
        weighted_contribution=None,
        signals=signals,
        coverage=(present_weight / total_signal_weight) if total_signal_weight else 0.0,
        missing_signals=[s.key for s in signals if not s.available],
    )


def score_ipo(
    bundle: AnalysisBundle,
    weights: dict[str, float] | None = None,
    weight_set: str = "seed-v1",
) -> ScoringResult:
    """Compute the transparent factor score.

    A factor with no available signal is dropped and the remaining weights are
    renormalised, so a missing input never enters as a zero score.
    """
    weights = dict(weights or SEED_WEIGHTS)
    notes: list[str] = []

    results = [_score_factor(f, bundle, weights.get(f.key, f.default_weight)) for f in FACTORS]

    total_weight = sum(r.configured_weight for r in results)
    covered_weight = sum(r.configured_weight for r in results if r.available)

    if covered_weight <= 0:
        notes.append("No factor had any available signal, so no overall score was produced.")
        return ScoringResult(
            weight_set=weight_set,
            overall_score=None,
            confidence_multiplier=0.0,
            covered_weight=0.0,
            total_weight=total_weight,
            factors=results,
            notes=notes,
        )

    overall = 0.0
    for r in results:
        if r.available:
            r.effective_weight = r.configured_weight / covered_weight
            r.weighted_contribution = r.effective_weight * r.score
            overall += r.weighted_contribution
        else:
            r.effective_weight = 0.0
            r.weighted_contribution = None

    dropped = [r.key for r in results if not r.available]
    if dropped:
        notes.append(
            "Weights renormalised after dropping factors with no available signal: "
            + ", ".join(dropped)
        )

    partial = [r.key for r in results if r.available and r.coverage < 1.0]
    if partial:
        notes.append(
            "Factors scored on a subset of their signals: "
            + ", ".join(f"{r} ({next(x.coverage for x in results if x.key == r):.0%})" for r in partial)
        )

    confidence = covered_weight / total_weight if total_weight else 0.0

    return ScoringResult(
        weight_set=weight_set,
        overall_score=overall,
        confidence_multiplier=confidence,
        covered_weight=covered_weight,
        total_weight=total_weight,
        factors=results,
        notes=notes,
    )
