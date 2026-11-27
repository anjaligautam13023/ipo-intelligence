from __future__ import annotations

import datetime as dt
import hashlib
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy.orm import Session

from app.core.enums import SourceType, VerificationStatus
from app.core.errors import SourceUnavailable, ValidationFailed
from app.core.logging import get_logger
from app.sources.base import AdapterResult, Capability, SourceAdapter, collection_log
from app.sources.ingest import add_financials, add_risk_factors, get_ipo

log = get_logger(__name__)

NUMBER = r"\(?-?[\d,]+(?:\.\d+)?\)?"
NUMBER_RE = re.compile(NUMBER)

UNIT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"in\s+crores?", re.I), "crore"),
    (re.compile(r"in\s+lakhs?|in\s+lacs?", re.I), "lakh"),
    (re.compile(r"in\s+millions?", re.I), "million"),
    (re.compile(r"in\s+thousands?", re.I), "thousand"),
)

FISCAL_RE = re.compile(r"(?:fiscal|financial\s+year|fy|year\s+ended[^\d]{0,20})\D{0,12}(20\d{2})", re.I)
MARCH_RE = re.compile(r"March\s+31,?\s+(20\d{2})", re.I)

#: Line labels in restated financial statements, mapped to our field names. Longest
#: match wins, so "revenue from operations" is not captured by "revenue".
LABEL_MAP: tuple[tuple[str, str], ...] = (
    ("revenue from operations", "revenue"),
    ("total income", "revenue"),
    ("other income", "other_income"),
    ("earnings before interest, tax, depreciation and amortisation", "ebitda"),
    ("ebitda", "ebitda"),
    ("depreciation and amortisation expense", "depreciation"),
    ("depreciation and amortization expense", "depreciation"),
    ("finance costs", "finance_cost"),
    ("profit before tax", "pbt"),
    ("restated profit for the year", "pat"),
    ("profit for the year", "pat"),
    ("profit after tax", "pat"),
    ("total assets", "total_assets"),
    ("total equity", "total_equity"),
    ("equity attributable to owners", "total_equity"),
    ("total borrowings", "total_debt"),
    ("total current assets", "current_assets"),
    ("total current liabilities", "current_liabilities"),
    ("inventories", "inventory"),
    ("cash and cash equivalents", "cash_and_equivalents"),
    ("net cash generated from operating activities", "operating_cash_flow"),
    ("net cash flow from operating activities", "operating_cash_flow"),
    ("purchase of property, plant and equipment", "capex"),
    ("contingent liabilities", "contingent_liabilities"),
    ("basic earnings per share", "eps_basic"),
    ("diluted earnings per share", "eps_diluted"),
)

PER_SHARE_FIELDS = {"eps_basic", "eps_diluted"}

FINANCIAL_PAGE_HINTS = (
    "restated",
    "statement of profit and loss",
    "statement of assets and liabilities",
    "balance sheet",
    "cash flow",
    "earnings per share",
)

RISK_HEADING_RE = re.compile(r"^\s*\d+\.\s+(.{20,220}?)\s*$")


@dataclass
class ExtractionCandidate:
    """A number found in the document, not yet accepted into the database."""

    field: str
    fiscal_year: str | None
    value: Decimal
    reported_unit: str
    page: int
    raw_line: str
    label: str
    confidence: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "fiscal_year": self.fiscal_year,
            "value": str(self.value),
            "reported_unit": self.reported_unit,
            "page": self.page,
            "raw_line": self.raw_line.strip()[:400],
            "label": self.label,
            "confidence": round(self.confidence, 3),
        }


@dataclass
class ExtractionReport:
    document_path: str
    document_checksum: str
    page_count: int
    detected_unit: str
    fiscal_years: list[str]
    candidates: list[ExtractionCandidate] = field(default_factory=list)
    risk_headings: list[dict[str, Any]] = field(default_factory=list)
    pages_scanned: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "document_path": self.document_path,
            "document_checksum": self.document_checksum,
            "page_count": self.page_count,
            "detected_unit": self.detected_unit,
            "fiscal_years": self.fiscal_years,
            "pages_scanned": self.pages_scanned,
            "candidates": [c.as_dict() for c in self.candidates],
            "risk_headings": self.risk_headings,
            "warnings": self.warnings,
            "requires_confirmation": True,
            "note": (
                "These are extraction candidates with page references, not accepted data. "
                "Nothing enters the database until the operator confirms a selection."
            ),
        }


def _parse_number(token: str) -> Decimal | None:
    text = token.strip().replace(",", "")
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()")
    if not text or text in {"-", "."}:
        return None
    try:
        value = Decimal(text)
    except Exception:  # noqa: BLE001 - a malformed token is simply not a number
        return None
    return -value if negative else value


def _detect_unit(text: str) -> str | None:
    for pattern, unit in UNIT_PATTERNS:
        if pattern.search(text):
            return unit
    return None


def _detect_fiscal_years(text: str) -> list[str]:
    years = {m.group(1) for m in FISCAL_RE.finditer(text)}
    years |= {m.group(1) for m in MARCH_RE.finditer(text)}
    return [f"FY{y}" for y in sorted(years, reverse=True)]


def _match_label(line: str) -> tuple[str, str] | None:
    lowered = line.lower()
    best: tuple[str, str] | None = None
    for label, field_name in LABEL_MAP:
        if label in lowered and (best is None or len(label) > len(best[0])):
            best = (label, field_name)
    return best


def _extract_text(path: Path) -> list[str]:
    """Page texts via PyMuPDF, falling back to pdfplumber when a page comes back empty."""
    try:
        import fitz
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise SourceUnavailable(f"PyMuPDF is not available: {exc}") from exc

    pages: list[str] = []
    with fitz.open(path) as doc:
        for page in doc:
            pages.append(page.get_text("text") or "")

    if any(not p.strip() for p in pages):
        try:
            import pdfplumber

            with pdfplumber.open(str(path)) as pdf:
                for i, page in enumerate(pdf.pages):
                    if i < len(pages) and not pages[i].strip():
                        pages[i] = page.extract_text() or ""
        except Exception as exc:  # noqa: BLE001 - fallback is best effort
            log.info("pdfplumber fallback did not help for %s: %s", path.name, exc)
    return pages


class RhpDocumentAdapter(SourceAdapter):
    """Extracts financial-statement candidates from a local RHP or DRHP PDF.

    The adapter never writes a figure on its own. It returns candidates with the page
    each came from, and a separate confirmation call persists only what the operator
    selected. That keeps an OCR or layout mistake from silently becoming a data point.
    """

    name = "rhp_document"
    source_type = str(SourceType.RHP)
    capabilities = (Capability.FINANCIALS, Capability.RISK_FACTORS)
    requires_credentials = False
    terms_note = (
        "Reads a PDF the operator has already downloaded. It does not fetch documents, so "
        "no site's access terms are involved."
    )

    def configuration_help(self) -> str:
        return (
            "Upload the PDF to /api/v1/ingest/document/extract. Review the candidates and "
            "POST the accepted subset to /api/v1/ingest/document/confirm."
        )

    def extract(
        self,
        path: str | Path,
        *,
        max_pages_to_scan: int = 60,
        is_drhp: bool = False,
    ) -> ExtractionReport:
        pdf_path = Path(path)
        if not pdf_path.exists():
            raise ValidationFailed(f"No document at {pdf_path}")

        checksum = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
        pages = _extract_text(pdf_path)
        whole = "\n".join(pages)

        detected_unit = _detect_unit(whole) or "absolute"
        fiscal_years = _detect_fiscal_years(whole)

        report = ExtractionReport(
            document_path=str(pdf_path),
            document_checksum=checksum,
            page_count=len(pages),
            detected_unit=detected_unit,
            fiscal_years=fiscal_years,
        )
        if detected_unit == "absolute":
            report.warnings.append(
                "No reporting unit such as 'in lakhs' or 'in crores' was found. Values are "
                "treated as absolute rupees, which is likely wrong for an offer document; "
                "set the unit explicitly when confirming."
            )
        if not fiscal_years:
            report.warnings.append(
                "No fiscal year headers were detected, so candidates carry no fiscal year "
                "and must be assigned one at confirmation."
            )

        scored = sorted(
            (
                (sum(1 for hint in FINANCIAL_PAGE_HINTS if hint in text.lower()), i)
                for i, text in enumerate(pages)
            ),
            reverse=True,
        )
        target_pages = [i for score, i in scored if score > 0][:max_pages_to_scan]
        report.pages_scanned = sorted(p + 1 for p in target_pages)

        for page_index in sorted(target_pages):
            text = pages[page_index]
            page_unit = _detect_unit(text) or detected_unit
            page_years = _detect_fiscal_years(text) or fiscal_years
            for line in text.splitlines():
                matched = _match_label(line)
                if matched is None:
                    continue
                label, field_name = matched
                tail = line.lower().split(label, 1)[1] if label in line.lower() else line
                numbers = [
                    n for n in (_parse_number(t) for t in NUMBER_RE.findall(tail)) if n is not None
                ]
                if not numbers:
                    continue
                for position, value in enumerate(numbers[: max(len(page_years), 1)]):
                    fiscal_year = page_years[position] if position < len(page_years) else None
                    report.candidates.append(
                        ExtractionCandidate(
                            field=field_name,
                            fiscal_year=fiscal_year,
                            value=value,
                            reported_unit="absolute" if field_name in PER_SHARE_FIELDS else page_unit,
                            page=page_index + 1,
                            raw_line=line,
                            label=label,
                            confidence=_confidence(
                                field_name, fiscal_year, len(numbers), len(page_years)
                            ),
                        )
                    )

        for page_index, text in enumerate(pages):
            if "risk factor" not in text.lower():
                continue
            for line in text.splitlines():
                m = RISK_HEADING_RE.match(line)
                if m:
                    report.risk_headings.append(
                        {"title": m.group(1).strip(), "page": page_index + 1}
                    )
            if len(report.risk_headings) > 200:
                break

        if is_drhp:
            report.warnings.append(
                "This is a draft document. Figures may change in the final RHP, so the "
                "source type is recorded as drhp with a lower trust tier."
            )
        log.info(
            "Extracted %d candidate(s) from %s across %d page(s)",
            len(report.candidates),
            pdf_path.name,
            len(report.pages_scanned),
        )
        return report

    def confirm(
        self,
        session: Session,
        ipo_id: int,
        *,
        accepted: Iterable[dict[str, Any]],
        document_checksum: str,
        source_url: str | None = None,
        source_name: str | None = None,
        is_drhp: bool = False,
        risk_factors: Iterable[dict[str, Any]] | None = None,
    ) -> AdapterResult:
        """Persist only the candidates the operator accepted, with page-level provenance."""
        ipo = get_ipo(session, ipo_id)
        grouped: dict[tuple[str, str], dict[str, Any]] = {}
        pages: dict[tuple[str, str], set[int]] = {}

        for item in accepted:
            fiscal_year = str(item.get("fiscal_year") or "").strip()
            field_name = str(item.get("field") or "").strip()
            if not fiscal_year or not field_name:
                raise ValidationFailed(
                    "Each accepted candidate needs both a field and a fiscal_year",
                    detail={"candidate": item},
                )
            unit = str(item.get("reported_unit") or "absolute")
            key = (fiscal_year, unit)
            row = grouped.setdefault(
                key, {"fiscal_year": fiscal_year, "reported_unit": unit, "is_restated": True}
            )
            row[field_name] = item.get("value")
            if item.get("page"):
                pages.setdefault(key, set()).add(int(item["page"]))

        if not grouped:
            raise ValidationFailed("No candidates were accepted, so nothing was written")

        meta = {
            "source_type": str(SourceType.DRHP if is_drhp else SourceType.RHP),
            "source_name": source_name or ("DRHP" if is_drhp else "RHP"),
            "source_url": source_url,
            "verification_status": str(VerificationStatus.REPORTED),
            "notes": "Extracted from the offer document and confirmed by the operator. "
            "Pages: "
            + ", ".join(
                f"{fy}:{sorted(p)}" for (fy, _), p in pages.items()
            ),
            "retrieved_at": dt.datetime.now(dt.timezone.utc),
        }

        with collection_log(
            session, "document_confirm", adapter=self.name, ipo_id=ipo.id, request_url=source_url
        ) as entry:
            created, updated = add_financials(session, ipo, list(grouped.values()), meta)
            risk_created = risk_updated = 0
            if risk_factors:
                risk_created, risk_updated = add_risk_factors(
                    session, ipo, list(risk_factors), meta
                )
            entry.records_created = created + risk_created
            entry.records_updated = updated + risk_updated
            entry.details = {
                "document_checksum": document_checksum,
                "fiscal_years": sorted({fy for fy, _ in grouped}),
                "pages": {fy: sorted(p) for (fy, _), p in pages.items()},
            }
            return AdapterResult(
                adapter=self.name,
                created=entry.records_created,
                updated=entry.records_updated,
                records=[entry.details],
                messages=[
                    f"Wrote {created + updated} financial period(s) for {ipo.slug} from the "
                    "offer document."
                ],
            )


def _confidence(
    field_name: str, fiscal_year: str | None, numbers_on_line: int, years_detected: int
) -> float:
    """Heuristic confidence for a candidate. It never admits a value on its own."""
    score = 0.5
    if fiscal_year:
        score += 0.2
    if years_detected and numbers_on_line == years_detected:
        score += 0.2
    elif numbers_on_line > max(years_detected, 1):
        score -= 0.15
    if field_name in PER_SHARE_FIELDS:
        score -= 0.05
    return max(0.05, min(0.9, score))
