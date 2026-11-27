from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.enums import SourceType
from app.sources.base import AdapterResult, Capability, SourceAdapter, collection_log
from app.sources.ingest import ingest_bundle


class ManualEntryAdapter(SourceAdapter):
    """Applies an operator-supplied payload transcribed from a primary document.

    This is the path that always works. Each payload carries its own `source` block
    naming the document it was read from, so a manually entered figure is as
    auditable as a fetched one, and no figure arrives without provenance.
    """

    name = "manual_entry"
    source_type = str(SourceType.MANUAL_ENTRY)
    capabilities = (
        Capability.IPO_DETAILS,
        Capability.FINANCIALS,
        Capability.SUBSCRIPTION,
        Capability.PEERS,
        Capability.MARKET_DATA,
        Capability.GMP,
        Capability.RISK_FACTORS,
        Capability.LISTING_RESULT,
    )
    requires_credentials = False
    terms_note = (
        "Transcription from a primary document the operator has lawful access to: the RHP, "
        "an exchange bid-detail page, or an audited financial statement."
    )

    def configuration_help(self) -> str:
        return (
            "No credentials needed. POST a payload to /api/v1/ingest/ipo with a `source` "
            "block giving source_type, source_name, source_url and retrieved_at."
        )

    def apply(self, session: Session, payload: dict[str, Any]) -> AdapterResult:
        with collection_log(
            session,
            "manual_ingest",
            adapter=self.name,
            request_url=(payload.get("source") or {}).get("source_url"),
        ) as entry:
            summary = ingest_bundle(session, payload)
            entry.ipo_id = summary["ipo_id"]
            entry.records_created = 1 if summary["created"] else 0
            entry.records_updated = 0 if summary["created"] else 1
            entry.details = summary
            return AdapterResult(
                adapter=self.name,
                created=entry.records_created,
                updated=entry.records_updated,
                records=[summary],
                messages=[
                    f"{'Created' if summary['created'] else 'Updated'} {summary['slug']} "
                    f"with {len(summary['fields_written'])} field(s) written."
                ],
            )
