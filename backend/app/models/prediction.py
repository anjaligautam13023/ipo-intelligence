from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import PredictionTarget
from app.models.base import Base, BigMoney, Money, TimestampMixin


class IpoPredictionSnapshot(Base, TimestampMixin):
    """Immutable copy of every input that fed one prediction run.

    `max_input_observed_at` is the newest timestamp of any input in the payload. The
    leakage guard refuses the snapshot if it is later than `prediction_timestamp`.
    """

    __tablename__ = "ipo_prediction_snapshots"
    __table_args__ = (
        UniqueConstraint("ipo_id", "input_hash", name="uq_prediction_snapshot_hash"),
        Index("ix_prediction_snapshots_ipo_ts", "ipo_id", "prediction_timestamp"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), index=True)

    prediction_timestamp: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    max_input_observed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    #: sha256 over the canonical JSON of `payload`; makes runs reproducible and de-duplicable.
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    feature_vector: Mapped[dict | None] = mapped_column(JSON)
    source_references: Mapped[list | None] = mapped_column(JSON)
    evidence_completeness: Mapped[float | None] = mapped_column(Float)
    missing_fields: Mapped[list | None] = mapped_column(JSON)

    predictions: Mapped[list["IpoPrediction"]] = relationship(back_populates="snapshot")


class IpoPrediction(Base, TimestampMixin):
    """One prediction. Append-only: corrections create a new row and set `superseded_by_id`."""

    __tablename__ = "ipo_predictions"
    __table_args__ = (
        UniqueConstraint(
            "ipo_id", "target", "model_version_id", "snapshot_id", name="uq_ipo_prediction_run"
        ),
        Index("ix_ipo_predictions_ipo_target", "ipo_id", "target"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), index=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("ipo_prediction_snapshots.id", ondelete="RESTRICT"), nullable=False
    )
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False
    )

    target: Mapped[str] = mapped_column(
        String(32), default=PredictionTarget.LISTING_OPEN_GAIN.value, nullable=False
    )
    prediction_timestamp: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    #: False => refusal. `refusal_reason` is set and all numeric fields stay NULL.
    is_numeric: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    refusal_reason: Mapped[str | None] = mapped_column(Text)

    issue_price_used: Mapped[Decimal | None] = mapped_column(Money)
    lot_size_used: Mapped[int | None] = mapped_column(Integer)

    base_listing_price: Mapped[Decimal | None] = mapped_column(Money)
    base_gain_pct: Mapped[float | None] = mapped_column(Float)
    bearish_listing_price: Mapped[Decimal | None] = mapped_column(Money)
    bearish_gain_pct: Mapped[float | None] = mapped_column(Float)
    bullish_listing_price: Mapped[Decimal | None] = mapped_column(Money)
    bullish_gain_pct: Mapped[float | None] = mapped_column(Float)

    #: Calibrated on historical out-of-sample residuals, not on model self-confidence.
    interval_lower_gain_pct: Mapped[float | None] = mapped_column(Float)
    interval_upper_gain_pct: Mapped[float | None] = mapped_column(Float)
    interval_nominal_coverage: Mapped[float | None] = mapped_column(Float)
    interval_method: Mapped[str | None] = mapped_column(String(64))
    interval_calibration_n: Mapped[int | None] = mapped_column(Integer)

    gain_per_share_inr: Mapped[Decimal | None] = mapped_column(Money)
    gross_profit_per_lot_inr: Mapped[Decimal | None] = mapped_column(Money)
    net_profit_per_lot_inr: Mapped[Decimal | None] = mapped_column(Money)
    charge_assumptions: Mapped[dict | None] = mapped_column(JSON)

    overall_score: Mapped[float | None] = mapped_column(Float)
    evidence_completeness: Mapped[float | None] = mapped_column(Float)
    factor_breakdown: Mapped[list | None] = mapped_column(JSON)
    formula_trace: Mapped[list | None] = mapped_column(JSON)
    supporting_factors: Mapped[list | None] = mapped_column(JSON)
    opposing_factors: Mapped[list | None] = mapped_column(JSON)
    missing_information: Mapped[list | None] = mapped_column(JSON)
    assumptions: Mapped[dict | None] = mapped_column(JSON)

    gmp_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    gmp_contribution_pct_points: Mapped[float | None] = mapped_column(Float)

    superseded_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("ipo_predictions.id", ondelete="SET NULL")
    )

    snapshot: Mapped[IpoPredictionSnapshot] = relationship(back_populates="predictions")
    errors: Mapped[list["IpoPredictionError"]] = relationship(
        back_populates="prediction", cascade="all, delete-orphan"
    )


class IpoActualResult(Base, TimestampMixin):
    """Verified listing-day outcome. Only `is_verified` rows may enter training."""

    __tablename__ = "ipo_actual_results"
    __table_args__ = (
        UniqueConstraint("ipo_id", "exchange", name="uq_ipo_actual_result_exchange"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), index=True)
    exchange: Mapped[str] = mapped_column(String(16), nullable=False)

    listing_date: Mapped[dt.date | None] = mapped_column(Date)
    issue_price_used: Mapped[Decimal | None] = mapped_column(Money)

    listing_open_price: Mapped[Decimal | None] = mapped_column(Money)
    listing_day_high: Mapped[Decimal | None] = mapped_column(Money)
    listing_day_low: Mapped[Decimal | None] = mapped_column(Money)
    listing_close_price: Mapped[Decimal | None] = mapped_column(Money)
    listing_day_volume: Mapped[int | None] = mapped_column(Integer)
    listing_day_turnover_inr: Mapped[Decimal | None] = mapped_column(BigMoney)

    actual_open_gain_pct: Mapped[float | None] = mapped_column(Float)
    actual_close_gain_pct: Mapped[float | None] = mapped_column(Float)

    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verified_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    source_id: Mapped[int | None] = mapped_column(ForeignKey("ipo_sources.id", ondelete="SET NULL"))
    notes: Mapped[str | None] = mapped_column(Text)

    errors: Mapped[list["IpoPredictionError"]] = relationship(back_populates="actual_result")


class IpoPredictionError(Base, TimestampMixin):
    """Signed error of one prediction against one verified outcome, with attribution."""

    __tablename__ = "ipo_prediction_errors"
    __table_args__ = (
        UniqueConstraint("prediction_id", "actual_result_id", name="uq_prediction_error_pair"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(
        ForeignKey("ipo_predictions.id", ondelete="CASCADE"), index=True
    )
    actual_result_id: Mapped[int] = mapped_column(
        ForeignKey("ipo_actual_results.id", ondelete="CASCADE"), index=True
    )
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id", ondelete="CASCADE"), index=True)
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False
    )
    target: Mapped[str] = mapped_column(String(32), nullable=False)

    predicted_gain_pct: Mapped[float] = mapped_column(Float, nullable=False)
    actual_gain_pct: Mapped[float] = mapped_column(Float, nullable=False)
    #: actual - predicted, in percentage points. Positive => under-prediction.
    error_pct_points: Mapped[float] = mapped_column(Float, nullable=False)
    absolute_error: Mapped[float] = mapped_column(Float, nullable=False)
    squared_error: Mapped[float] = mapped_column(Float, nullable=False)

    direction_correct: Mapped[bool | None] = mapped_column(Boolean)
    scenario_bracketed: Mapped[bool | None] = mapped_column(Boolean)
    closest_scenario: Mapped[str | None] = mapped_column(String(12))
    interval_covered: Mapped[bool | None] = mapped_column(Boolean)

    #: Reason codes from learning.error_analysis, each with its supporting metric.
    attribution: Mapped[list | None] = mapped_column(JSON)
    segment_tags: Mapped[dict | None] = mapped_column(JSON)
    analysed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    prediction: Mapped[IpoPrediction] = relationship(back_populates="errors")
    actual_result: Mapped[IpoActualResult] = relationship(back_populates="errors")
