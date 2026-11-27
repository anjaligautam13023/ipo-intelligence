from __future__ import annotations

import datetime as dt
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterator

from sqlalchemy.orm import Session

from app.core.enums import JobStatus, SourceType, VerificationStatus, trust_tier
from app.core.errors import SourceNotConfigured
from app.core.logging import get_logger
from app.models import DataCollectionLog, IpoSource

log = get_logger(__name__)


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class Capability(str, Enum):
    DISCOVER = "discover"
    IPO_DETAILS = "ipo_details"
    FINANCIALS = "financials"
    SUBSCRIPTION = "subscription"
    PEERS = "peers"
    MARKET_DATA = "market_data"
    GMP = "gmp"
    LISTING_RESULT = "listing_result"
    RISK_FACTORS = "risk_factors"


@dataclass
class FieldValue:
    """One retrieved value together with everything needed to audit it."""

    field_path: str
    value: Any
    source_type: str
    source_name: str | None = None
    source_url: str | None = None
    retrieved_at: dt.datetime = field(default_factory=now)
    published_at: dt.datetime | None = None
    document_page: int | None = None
    document_checksum: str | None = None
    verification_status: str = str(VerificationStatus.REPORTED)
    confidence: float | None = None
    notes: str | None = None

    @property
    def quality(self) -> float:
        return self.confidence if self.confidence is not None else trust_tier(self.source_type)


def persist_source(
    session: Session,
    ipo_id: int | None,
    value: FieldValue,
    *,
    entity_table: str | None = None,
    entity_id: int | None = None,
) -> IpoSource:
    """Write a provenance row. Every ingested value of consequence goes through here."""
    numeric = None
    if isinstance(value.value, (int, float)) and not isinstance(value.value, bool):
        numeric = value.value
    row = IpoSource(
        ipo_id=ipo_id,
        field_path=value.field_path,
        entity_table=entity_table,
        entity_id=entity_id,
        value_text=None if numeric is not None else (None if value.value is None else str(value.value)),
        value_numeric=numeric,
        source_type=value.source_type,
        source_name=value.source_name,
        source_url=value.source_url,
        document_page=value.document_page,
        document_checksum=value.document_checksum,
        retrieved_at=value.retrieved_at,
        published_at=value.published_at,
        verification_status=value.verification_status,
        confidence=value.quality,
        notes=value.notes,
    )
    session.add(row)
    session.flush()
    return row


@dataclass
class AdapterResult:
    """What one adapter run produced, including what it could not get."""

    adapter: str
    created: int = 0
    updated: int = 0
    skipped: int = 0
    unavailable_fields: list[str] = field(default_factory=list)
    records: list[dict[str, Any]] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "adapter": self.adapter,
            "created": self.created,
            "updated": self.updated,
            "skipped": self.skipped,
            "unavailable_fields": self.unavailable_fields,
            "records": self.records,
            "messages": self.messages,
        }


class SourceAdapter:
    """Base class for every data source.

    Subclasses override only the capabilities they genuinely implement. Unimplemented
    capabilities keep raising `SourceNotConfigured`, so a caller can never mistake a
    silent no-op for a successful fetch.
    """

    name: str = "abstract"
    source_type: str = str(SourceType.MANUAL_ENTRY)
    capabilities: tuple[Capability, ...] = ()
    requires_credentials: bool = False
    terms_note: str = ""
    documentation_url: str | None = None

    def is_configured(self) -> bool:
        return not self.requires_credentials

    def configuration_help(self) -> str:
        return "No configuration required."

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "source_type": self.source_type,
            "capabilities": [c.value for c in self.capabilities],
            "requires_credentials": self.requires_credentials,
            "configured": self.is_configured(),
            "trust_tier": trust_tier(self.source_type),
            "terms_note": self.terms_note,
            "documentation_url": self.documentation_url,
            "configuration_help": self.configuration_help(),
        }

    def _unsupported(self, capability: Capability) -> SourceNotConfigured:
        return SourceNotConfigured(
            f"Adapter '{self.name}' does not provide {capability.value}.",
            detail={"adapter": self.name, "capability": capability.value},
        )

    def _unconfigured(self, capability: Capability) -> SourceNotConfigured:
        return SourceNotConfigured(
            f"Adapter '{self.name}' is not configured for {capability.value}. "
            + self.configuration_help(),
            detail={
                "adapter": self.name,
                "capability": capability.value,
                "requires_credentials": self.requires_credentials,
                "terms_note": self.terms_note,
            },
        )

    def discover(self, session: Session, **kwargs: Any) -> AdapterResult:
        raise self._unsupported(Capability.DISCOVER)

    def fetch_details(self, session: Session, ipo_id: int, **kwargs: Any) -> AdapterResult:
        raise self._unsupported(Capability.IPO_DETAILS)

    def fetch_subscription(self, session: Session, ipo_id: int, **kwargs: Any) -> AdapterResult:
        raise self._unsupported(Capability.SUBSCRIPTION)

    def fetch_financials(self, session: Session, ipo_id: int, **kwargs: Any) -> AdapterResult:
        raise self._unsupported(Capability.FINANCIALS)

    def fetch_market_data(self, session: Session, ipo_id: int, **kwargs: Any) -> AdapterResult:
        raise self._unsupported(Capability.MARKET_DATA)

    def fetch_gmp(self, session: Session, ipo_id: int, **kwargs: Any) -> AdapterResult:
        raise self._unsupported(Capability.GMP)

    def fetch_listing_result(self, session: Session, ipo_id: int, **kwargs: Any) -> AdapterResult:
        raise self._unsupported(Capability.LISTING_RESULT)


@contextmanager
def collection_log(
    session: Session,
    job_name: str,
    *,
    adapter: str | None = None,
    ipo_id: int | None = None,
    request_url: str | None = None,
) -> Iterator[DataCollectionLog]:
    """Record one adapter invocation, success or failure, with timings.

    On success the row is flushed and committed with the caller's transaction. On
    failure the partial work is rolled back and a failure row is committed on its own,
    so a failed fetch leaves a durable trace and never a half-ingested record.
    """
    started = now()
    entry = DataCollectionLog(
        job_name=job_name,
        adapter=adapter,
        ipo_id=ipo_id,
        started_at=started,
        status=str(JobStatus.SUCCESS),
        request_url=request_url,
    )
    session.add(entry)
    session.flush()
    try:
        yield entry
    except Exception as exc:  # noqa: BLE001 - logged then re-raised
        session.rollback()
        finished = now()
        failure = DataCollectionLog(
            job_name=job_name,
            adapter=adapter,
            ipo_id=ipo_id,
            started_at=started,
            finished_at=finished,
            duration_seconds=(finished - started).total_seconds(),
            status=str(JobStatus.FAILED),
            request_url=request_url,
            error_type=type(exc).__name__,
            message=str(exc)[:2000],
        )
        session.add(failure)
        session.commit()
        log.warning("%s via %s failed: %s", job_name, adapter, exc)
        raise
    else:
        entry.finished_at = now()
        entry.duration_seconds = (entry.finished_at - entry.started_at).total_seconds()
        session.flush()
