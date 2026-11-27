from __future__ import annotations

import datetime as dt
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.enums import Exchange, SourceType, VerificationStatus
from app.core.errors import SourceUnavailable
from app.core.logging import get_logger
from app.sources.base import AdapterResult, Capability, SourceAdapter, collection_log
from app.sources.ingest import (
    add_gmp_observations,
    add_market_data,
    add_subscriptions,
    get_ipo,
    ingest_bundle,
)

log = get_logger(__name__)

#: The payload shape a configured provider must return. It is the same schema the
#: manual ingest endpoint accepts, documented in docs/data_sources.md, so no provider
#: specific parsing is hidden inside the adapter.
CONTRACT_DOC = "docs/data_sources.md#provider-response-contract"


class HttpProviderAdapter(SourceAdapter):
    """Base for any adapter that calls a configured HTTP endpoint.

    No endpoint is assumed to exist. The adapter refuses to run unless the operator
    has both enabled network adapters and supplied a base URL for a feed they are
    entitled to use, and it never substitutes a value when a call fails.
    """

    requires_credentials = True
    provider_setting = "none"

    def base_url(self) -> str | None:
        raise NotImplementedError

    def api_key(self) -> str | None:
        return None

    def provider_name(self) -> str:
        return self.provider_setting

    def is_configured(self) -> bool:
        return bool(settings.allow_network_adapters and self.base_url())

    def configuration_help(self) -> str:
        return (
            "Set ALLOW_NETWORK_ADAPTERS=true and point this adapter's base URL setting at a "
            f"feed you are licensed to use. The endpoint must return the schema in {CONTRACT_DOC}. "
            "No public endpoint is configured by default."
        )

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "User-Agent": settings.http_user_agent}
        key = self.api_key()
        if key:
            header = settings.exchange_api_key_header or "Authorization"
            headers[header] = key
        return headers

    def _get(self, session: Session, path: str, params: dict[str, Any], job: str, ipo_id: int | None):
        if not self.is_configured():
            raise self._unconfigured(Capability.IPO_DETAILS)
        url = f"{str(self.base_url()).rstrip('/')}/{path.lstrip('/')}"
        with collection_log(
            session, job, adapter=self.name, ipo_id=ipo_id, request_url=url
        ) as entry:
            try:
                response = httpx.get(
                    url,
                    params=params,
                    headers=self._headers(),
                    timeout=settings.http_timeout_seconds,
                    follow_redirects=False,
                )
            except httpx.HTTPError as exc:
                raise SourceUnavailable(
                    f"{self.name} request failed: {exc}", detail={"url": url}
                ) from exc
            entry.http_status = response.status_code
            if response.status_code != 200:
                raise SourceUnavailable(
                    f"{self.name} returned HTTP {response.status_code}",
                    detail={"url": url, "body": response.text[:500]},
                )
            try:
                payload = response.json()
            except ValueError as exc:
                raise SourceUnavailable(
                    f"{self.name} returned a non-JSON body", detail={"url": url}
                ) from exc
            entry.details = {"keys": sorted(payload)[:40] if isinstance(payload, dict) else None}
            return payload, entry

    def probe(self) -> dict[str, Any]:
        """Report honestly whether the configured endpoint answers, without guessing."""
        if not settings.allow_network_adapters:
            return {
                "adapter": self.name,
                "reachable": False,
                "reason": "Network adapters are disabled (ALLOW_NETWORK_ADAPTERS is false).",
            }
        url = self.base_url()
        if not url:
            return {
                "adapter": self.name,
                "reachable": False,
                "reason": "No base URL is configured for this adapter.",
            }
        try:
            response = httpx.get(
                url, headers=self._headers(), timeout=settings.http_timeout_seconds
            )
        except httpx.HTTPError as exc:
            return {"adapter": self.name, "reachable": False, "url": url, "reason": str(exc)}
        return {
            "adapter": self.name,
            "reachable": response.status_code < 400,
            "url": url,
            "http_status": response.status_code,
            "content_type": response.headers.get("content-type"),
        }


class ExchangeFeedAdapter(HttpProviderAdapter):
    """IPO master data, bid details and listing-day quotes from a licensed feed.

    NSE and BSE publish this information on their websites for human readers. Their
    terms of use do not permit automated retrieval, and neither offers a free public
    API for it, so this adapter is wired to a licensed redistributor instead and ships
    disabled.
    """

    name = "exchange_feed"
    source_type = str(SourceType.LICENSED_PROVIDER)
    capabilities = (
        Capability.DISCOVER,
        Capability.IPO_DETAILS,
        Capability.SUBSCRIPTION,
        Capability.LISTING_RESULT,
    )
    provider_setting = "exchange"
    terms_note = (
        "NSE and BSE do not offer a public API for IPO data and their website terms "
        "prohibit automated access. Configure a licensed redistributor here. Values "
        "arrive with source_type licensed_provider, not exchange_nse, unless the "
        "operator marks the feed as an authorised exchange channel."
    )
    documentation_url = CONTRACT_DOC

    def base_url(self) -> str | None:
        return settings.exchange_base_url

    def api_key(self) -> str | None:
        return settings.exchange_api_key

    def provider_name(self) -> str:
        return settings.exchange_provider

    def discover(self, session: Session, **kwargs: Any) -> AdapterResult:
        payload, entry = self._get(
            session, "ipos", {"segment": "mainboard", **kwargs}, "discover_ipos", None
        )
        items = payload.get("ipos") if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            raise SourceUnavailable(
                f"{self.name} discovery response did not contain an 'ipos' list",
                detail={"contract": CONTRACT_DOC},
            )
        result = AdapterResult(adapter=self.name)
        for item in items:
            item.setdefault("source", {})
            item["source"].setdefault("source_type", self.source_type)
            item["source"].setdefault("source_name", self.provider_name())
            item["source"].setdefault("retrieved_at", dt.datetime.now(dt.timezone.utc).isoformat())
            summary = ingest_bundle(session, item)
            result.created += int(summary["created"])
            result.updated += int(not summary["created"])
            result.records.append(summary)
        entry.records_created = result.created
        entry.records_updated = result.updated
        return result

    def fetch_subscription(self, session: Session, ipo_id: int, **kwargs: Any) -> AdapterResult:
        ipo = get_ipo(session, ipo_id)
        payload, entry = self._get(
            session, f"ipos/{ipo.slug}/subscription", kwargs, "fetch_subscription", ipo.id
        )
        rows = payload.get("subscriptions") if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise SourceUnavailable(
                "Subscription response did not contain a 'subscriptions' list",
                detail={"contract": CONTRACT_DOC},
            )
        meta = {
            "source_type": self.source_type,
            "source_name": self.provider_name(),
            "verification_status": str(VerificationStatus.REPORTED),
        }
        created, updated = add_subscriptions(session, ipo, rows, meta)
        entry.records_created, entry.records_updated = created, updated
        return AdapterResult(adapter=self.name, created=created, updated=updated)

    def fetch_listing_result(self, session: Session, ipo_id: int, **kwargs: Any) -> AdapterResult:
        from app.learning.verify import ListingQuote, record_actual_result
        from app.sources.ingest import to_date, to_decimal

        ipo = get_ipo(session, ipo_id)
        payload, entry = self._get(
            session, f"ipos/{ipo.slug}/listing", kwargs, "fetch_listing_result", ipo.id
        )
        quotes = payload.get("listing_quotes") if isinstance(payload, dict) else payload
        if not isinstance(quotes, list) or not quotes:
            raise SourceUnavailable(
                "Listing response did not contain a 'listing_quotes' list",
                detail={"contract": CONTRACT_DOC},
            )
        result = AdapterResult(adapter=self.name)
        for item in quotes:
            exchange = str(item.get("exchange") or Exchange.NSE).upper()
            quote = ListingQuote(
                exchange=exchange,
                listing_date=to_date(item.get("listing_date")),
                open_price=to_decimal(item.get("open_price")),
                day_high=to_decimal(item.get("day_high")),
                day_low=to_decimal(item.get("day_low")),
                close_price=to_decimal(item.get("close_price")),
                volume=int(item["volume"]) if item.get("volume") else None,
                turnover_inr=to_decimal(item.get("turnover_inr")),
                source_type=self.source_type,
                source_name=self.provider_name(),
                source_url=str(self.base_url()),
            )
            record_actual_result(
                session,
                ipo,
                quote,
                verified=False,
                notes=(
                    "Recorded from a licensed provider. Mark it verified only after "
                    "cross-checking the official exchange record."
                ),
            )
            result.created += 1
            result.messages.append(
                f"{exchange} listing prices recorded as unverified pending an official "
                "cross-check, so this outcome is excluded from training until then."
            )
        entry.records_created = result.created
        return result


class MarketDataFeedAdapter(HttpProviderAdapter):
    """Index levels, volatility and sector indices from a licensed market data feed."""

    name = "market_data_feed"
    source_type = str(SourceType.LICENSED_PROVIDER)
    capabilities = (Capability.MARKET_DATA,)
    provider_setting = "market_data"
    terms_note = (
        "Index values are licensed data. Configure a provider you have rights to use; "
        "nothing is fetched by default."
    )
    documentation_url = CONTRACT_DOC

    def base_url(self) -> str | None:
        return settings.market_data_base_url

    def api_key(self) -> str | None:
        return settings.market_data_api_key

    def provider_name(self) -> str:
        return settings.market_data_provider

    def fetch_market_data(self, session: Session, ipo_id: int, **kwargs: Any) -> AdapterResult:
        ipo = get_ipo(session, ipo_id)
        payload, entry = self._get(session, "market/snapshot", kwargs, "fetch_market_data", ipo.id)
        rows = payload.get("market_data") if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise SourceUnavailable(
                "Market data response did not contain a 'market_data' list",
                detail={"contract": CONTRACT_DOC},
            )
        meta = {"source_type": self.source_type, "source_name": self.provider_name()}
        created, updated = add_market_data(session, ipo, rows, meta)
        entry.records_created, entry.records_updated = created, updated
        return AdapterResult(adapter=self.name, created=created, updated=updated)


class GmpFeedAdapter(HttpProviderAdapter):
    """Grey market premium readings from a configured aggregator.

    Disabled by default. GMP is an unregulated over-the-counter quote with no
    authoritative source, so anything collected here is stored as unofficial and
    unverified and is excluded from evidence completeness.
    """

    name = "gmp_feed"
    source_type = str(SourceType.UNOFFICIAL_GMP)
    capabilities = (Capability.GMP,)
    provider_setting = "gmp"
    terms_note = (
        "Grey market premium has no authoritative source and is not exchange data. Check "
        "the aggregator's terms before enabling this adapter. Readings are stored as "
        "unofficial and never raise evidence confidence."
    )
    documentation_url = CONTRACT_DOC

    def base_url(self) -> str | None:
        return settings.gmp_base_url

    def api_key(self) -> str | None:
        return settings.gmp_api_key

    def provider_name(self) -> str:
        return settings.gmp_provider

    def fetch_gmp(self, session: Session, ipo_id: int, **kwargs: Any) -> AdapterResult:
        ipo = get_ipo(session, ipo_id)
        payload, entry = self._get(session, f"gmp/{ipo.slug}", kwargs, "fetch_gmp", ipo.id)
        rows = payload.get("gmp_observations") if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise SourceUnavailable(
                "GMP response did not contain a 'gmp_observations' list",
                detail={"contract": CONTRACT_DOC},
            )
        meta = {
            "source_type": self.source_type,
            "source_name": self.provider_name(),
            "verification_status": str(VerificationStatus.UNVERIFIED),
            "notes": "Unofficial grey market premium.",
        }
        created, updated = add_gmp_observations(session, ipo, rows, meta)
        entry.records_created, entry.records_updated = created, updated
        return AdapterResult(
            adapter=self.name,
            created=created,
            updated=updated,
            messages=["Grey market premium stored as unofficial, unverified sentiment data."],
        )
