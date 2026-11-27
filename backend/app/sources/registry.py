from __future__ import annotations

from typing import Any

from app.core.errors import NotFound
from app.sources.base import Capability, SourceAdapter
from app.sources.csv_import import CsvImportAdapter
from app.sources.http_provider import (
    ExchangeFeedAdapter,
    GmpFeedAdapter,
    MarketDataFeedAdapter,
)
from app.sources.manual import ManualEntryAdapter
from app.sources.rhp_pdf import RhpDocumentAdapter

_ADAPTERS: dict[str, SourceAdapter] = {}


def register(adapter: SourceAdapter) -> SourceAdapter:
    _ADAPTERS[adapter.name] = adapter
    return adapter


register(ManualEntryAdapter())
register(CsvImportAdapter())
register(RhpDocumentAdapter())
register(ExchangeFeedAdapter())
register(MarketDataFeedAdapter())
register(GmpFeedAdapter())


def get(name: str) -> SourceAdapter:
    adapter = _ADAPTERS.get(name)
    if adapter is None:
        raise NotFound(f"No source adapter named {name!r}. Available: {sorted(_ADAPTERS)}")
    return adapter


def all_adapters() -> list[SourceAdapter]:
    return list(_ADAPTERS.values())


def describe_all() -> list[dict[str, Any]]:
    return [a.describe() for a in _ADAPTERS.values()]


def for_capability(capability: Capability, *, configured_only: bool = True) -> list[SourceAdapter]:
    """Adapters that provide a capability, preferring the most trusted source type.

    The calculation engine never calls an adapter directly, so swapping providers is a
    registry change and nothing downstream has to be touched.
    """
    out = [a for a in _ADAPTERS.values() if capability in a.capabilities]
    if configured_only:
        out = [a for a in out if a.is_configured()]
    from app.core.enums import trust_tier

    return sorted(out, key=lambda a: trust_tier(a.source_type), reverse=True)


def capability_coverage() -> dict[str, dict[str, Any]]:
    """Which capabilities currently have a usable adapter, and which do not."""
    coverage: dict[str, dict[str, Any]] = {}
    for capability in Capability:
        configured = [a.name for a in for_capability(capability, configured_only=True)]
        declared = [a.name for a in for_capability(capability, configured_only=False)]
        coverage[capability.value] = {
            "configured_adapters": configured,
            "declared_adapters": declared,
            "available": bool(configured),
            "note": None
            if configured
            else "No configured adapter. Data for this capability must be supplied manually "
            "or by CSV, and is otherwise reported as unavailable.",
        }
    return coverage
