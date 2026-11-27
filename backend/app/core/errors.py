from __future__ import annotations

INSUFFICIENT_EVIDENCE_MESSAGE = (
    "Insufficient verified evidence to generate a reliable listing gain estimate."
)


class PlatformError(Exception):
    """Base class for domain errors that map to a 4xx/5xx API response."""

    status_code = 500
    code = "platform_error"

    def __init__(self, message: str, *, detail: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail or {}


class InsufficientEvidence(PlatformError):
    """Raised instead of returning a fabricated number."""

    status_code = 422
    code = "insufficient_evidence"

    def __init__(self, missing: list[str], completeness: float, *, detail: dict | None = None):
        payload = {"missing": missing, "evidence_completeness": completeness}
        payload.update(detail or {})
        super().__init__(INSUFFICIENT_EVIDENCE_MESSAGE, detail=payload)
        self.missing = missing
        self.completeness = completeness


class SourceUnavailable(PlatformError):
    """An adapter could not retrieve data. Never swallowed into a default value."""

    status_code = 503
    code = "source_unavailable"


class SourceNotConfigured(SourceUnavailable):
    """Adapter exists but required credentials/terms acceptance are absent."""

    code = "source_not_configured"


class DuplicateRecord(PlatformError):
    status_code = 409
    code = "duplicate_record"


class NotFound(PlatformError):
    status_code = 404
    code = "not_found"


class ValidationFailed(PlatformError):
    status_code = 400
    code = "validation_failed"


class LeakageDetected(PlatformError):
    """A feature row referenced information dated after the prediction timestamp."""

    status_code = 500
    code = "leakage_detected"
