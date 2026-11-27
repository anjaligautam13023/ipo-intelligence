from __future__ import annotations

import datetime as dt

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import JobStatus
from app.models.base import Base, TimestampMixin


class DataCollectionLog(Base, TimestampMixin):
    """One adapter invocation. Failures are recorded, never converted into values."""

    __tablename__ = "data_collection_logs"
    __table_args__ = (
        Index("ix_data_collection_logs_job", "job_name", "started_at"),
        Index("ix_data_collection_logs_ipo", "ipo_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    job_name: Mapped[str] = mapped_column(String(80), nullable=False)
    adapter: Mapped[str | None] = mapped_column(String(80))
    ipo_id: Mapped[int | None] = mapped_column(ForeignKey("ipos.id", ondelete="SET NULL"))

    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[float | None] = mapped_column(Float)

    status: Mapped[str] = mapped_column(String(12), default=JobStatus.SUCCESS.value, nullable=False)
    records_created: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    records_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    records_skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    request_url: Mapped[str | None] = mapped_column(Text)
    http_status: Mapped[int | None] = mapped_column(Integer)
    message: Mapped[str | None] = mapped_column(Text)
    error_type: Mapped[str | None] = mapped_column(String(80))
    details: Mapped[dict | None] = mapped_column(JSON)
