from __future__ import annotations

import csv
import io
from typing import Any, Iterable

from sqlalchemy.orm import Session

from app.core.enums import SourceType
from app.core.errors import ValidationFailed
from app.core.logging import get_logger
from app.sources.base import AdapterResult, Capability, SourceAdapter, collection_log
from app.sources.ingest import (
    add_financials,
    add_gmp_observations,
    add_market_data,
    add_peers,
    add_risk_factors,
    add_subscriptions,
    get_ipo,
    ipo_slug,
    to_date,
    upsert_ipo,
)

log = get_logger(__name__)

#: Which child collection each CSV kind feeds, and the loader that handles it.
KINDS = {
    "ipos": None,
    "financials": add_financials,
    "subscriptions": add_subscriptions,
    "peers": add_peers,
    "market_data": add_market_data,
    "gmp": add_gmp_observations,
    "risk_factors": add_risk_factors,
}


def _rows(text: str) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise ValidationFailed("CSV has no header row")
    out: list[dict[str, Any]] = []
    for raw in reader:
        row = {
            (k or "").strip(): (v.strip() if isinstance(v, str) else v)
            for k, v in raw.items()
            if k
        }
        if any(v not in (None, "") for v in row.values()):
            out.append({k: (None if v == "" else v) for k, v in row.items()})
    return out


class CsvImportAdapter(SourceAdapter):
    """Bulk loader for historical IPO data held in spreadsheets.

    Building the historical dataset the learning loop needs is a bulk job, so this
    adapter exists to make that one upload rather than hundreds of API calls. Every
    row still records where it came from, through the `source_*` columns or the
    request's source block.
    """

    name = "csv_import"
    source_type = str(SourceType.CSV_IMPORT)
    capabilities = (
        Capability.IPO_DETAILS,
        Capability.FINANCIALS,
        Capability.SUBSCRIPTION,
        Capability.PEERS,
        Capability.MARKET_DATA,
        Capability.GMP,
        Capability.RISK_FACTORS,
    )
    requires_credentials = False
    terms_note = (
        "The operator is responsible for having the right to use the uploaded file. Rows "
        "loaded this way are marked csv_import and carry a lower trust tier than an "
        "official exchange or filing source."
    )

    def configuration_help(self) -> str:
        return (
            "POST a file to /api/v1/ingest/csv?kind=<ipos|financials|subscriptions|peers|"
            "market_data|gmp|risk_factors>. Child kinds need an `ipo_slug` column, or a "
            "`company_name` plus `open_date` pair to resolve one."
        )

    def load(
        self,
        session: Session,
        *,
        kind: str,
        text: str,
        source: dict[str, Any] | None = None,
    ) -> AdapterResult:
        if kind not in KINDS:
            raise ValidationFailed(
                f"Unknown CSV kind {kind!r}. Supported: {sorted(KINDS)}"
            )

        meta = {
            "source_type": self.source_type,
            "source_name": (source or {}).get("source_name") or "operator CSV upload",
            "source_url": (source or {}).get("source_url"),
            **{
                k: v
                for k, v in (source or {}).items()
                if k in {"retrieved_at", "published_at", "verification_status", "confidence", "notes"}
            },
        }

        with collection_log(session, f"csv_import:{kind}", adapter=self.name) as entry:
            rows = _rows(text)
            if not rows:
                raise ValidationFailed("CSV contained no data rows")
            if kind == "ipos":
                result = self._load_ipos(session, rows, meta)
            else:
                result = self._load_children(session, kind, rows, meta)
            entry.records_created = result.created
            entry.records_updated = result.updated
            entry.records_skipped = result.skipped
            entry.details = {"kind": kind, "row_count": len(rows), "messages": result.messages}
            result.messages.insert(0, f"{len(rows)} data row(s) parsed.")
            return result

    def _load_ipos(
        self, session: Session, rows: Iterable[dict[str, Any]], meta: dict[str, Any]
    ) -> AdapterResult:
        result = AdapterResult(adapter=self.name)
        for index, row in enumerate(rows, start=2):
            payload = {k: v for k, v in row.items() if v is not None}
            payload["source"] = {**meta, **_row_source(row)}
            try:
                ipo, created, written = upsert_ipo(session, payload)
            except ValidationFailed as exc:
                result.skipped += 1
                result.messages.append(f"row {index}: {exc.message}")
                continue
            result.created += int(created)
            result.updated += int(not created)
            result.records.append({"slug": ipo.slug, "created": created, "fields": written})
        return result

    def _load_children(
        self, session: Session, kind: str, rows: list[dict[str, Any]], meta: dict[str, Any]
    ) -> AdapterResult:
        loader = KINDS[kind]
        assert loader is not None
        grouped: dict[int, list[dict[str, Any]]] = {}
        result = AdapterResult(adapter=self.name)

        for index, row in enumerate(rows, start=2):
            try:
                ipo_id = self._resolve_ipo_id(session, row)
            except ValidationFailed as exc:
                result.skipped += 1
                result.messages.append(f"row {index}: {exc.message}")
                continue
            grouped.setdefault(ipo_id, []).append(row)

        for ipo_id, group in grouped.items():
            ipo = get_ipo(session, ipo_id)
            created, updated = loader(session, ipo, group, meta)
            result.created += created
            result.updated += updated
            result.records.append({"slug": ipo.slug, "created": created, "updated": updated})
        return result

    def _resolve_ipo_id(self, session: Session, row: dict[str, Any]) -> int:
        from sqlalchemy import select

        from app.models import Ipo

        slug = row.get("ipo_slug") or row.get("slug")
        if not slug:
            company = row.get("company_name")
            if not company:
                raise ValidationFailed("Need ipo_slug, or company_name with open_date")
            slug = ipo_slug(str(company), to_date(row.get("open_date")))
        ipo = session.scalars(select(Ipo).where(Ipo.slug == slug)).first()
        if ipo is None:
            raise ValidationFailed(f"No IPO matches slug {slug!r}; load the ipos CSV first")
        return ipo.id


def _row_source(row: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for column, key in (
        ("source_name", "source_name"),
        ("source_url", "source_url"),
        ("retrieved_at", "retrieved_at"),
        ("verification_status", "verification_status"),
    ):
        if row.get(column):
            out[key] = row[column]
    return out
