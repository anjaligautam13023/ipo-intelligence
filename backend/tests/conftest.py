from __future__ import annotations

import datetime as dt
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any, Iterator

import pytest

TEST_DB_DIR = Path(tempfile.gettempdir()) / "ipo_intelligence_tests"
TEST_DB_DIR.mkdir(parents=True, exist_ok=True)
_DB_PATH = TEST_DB_DIR / f"{uuid.uuid4().hex}.db"

os.environ.setdefault("DATABASE_URL", f"sqlite+pysqlite:///{_DB_PATH.as_posix()}")
os.environ.setdefault("ENABLE_SCHEDULER", "false")
os.environ.setdefault("ALLOW_NETWORK_ADAPTERS", "false")
os.environ.setdefault("LOG_LEVEL", "ERROR")
os.environ.setdefault("ARTIFACT_DIR", str(TEST_DB_DIR / "models"))

from app.core.enums import (  # noqa: E402
    Exchange,
    InvestorCategory,
    IpoStatus,
    SourceType,
    VerificationStatus,
)
from app.db import SessionLocal, engine  # noqa: E402
from app.models import Base  # noqa: E402
from app.sources.ingest import ingest_bundle  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _schema() -> Iterator[None]:
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture
def session() -> Iterator[Any]:
    """A session on a clean set of tables for each test."""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        yield db
        db.rollback()
    finally:
        db.close()


@pytest.fixture
def client(session) -> Iterator[Any]:
    from fastapi.testclient import TestClient

    from app.db import get_session
    from app.main import app

    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def source_block(source_type: SourceType = SourceType.RHP, **extra: Any) -> dict[str, Any]:
    return {
        "source_type": str(source_type),
        "source_name": "test fixture",
        "source_url": "https://example.invalid/rhp.pdf",
        "retrieved_at": dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc).isoformat(),
        "verification_status": str(VerificationStatus.REPORTED),
        **extra,
    }


def financial_rows(
    *,
    revenue: float = 1000.0,
    pat: float = 100.0,
    growth: float = 0.2,
    unit: str = "crore",
) -> list[dict[str, Any]]:
    rows = []
    rev = revenue / ((1 + growth) ** 2)
    profit = pat / ((1 + growth) ** 2)
    for year in (2024, 2025, 2026):
        rows.append(
            {
                "fiscal_year": f"FY{year}",
                "period_end": dt.date(year, 3, 31).isoformat(),
                "months_in_period": 12,
                "is_audited": True,
                "is_restated": True,
                "reported_unit": unit,
                "revenue": round(rev, 2),
                "ebitda": round(profit * 1.8, 2),
                "depreciation": round(rev * 0.03, 2),
                "ebit": round(profit * 1.5, 2),
                "pat": round(profit, 2),
                "total_equity": round(rev * 0.6, 2),
                "total_debt": round(rev * 0.3, 2),
                "current_assets": round(rev * 0.45, 2),
                "current_liabilities": round(rev * 0.25, 2),
                "cash_and_equivalents": round(rev * 0.05, 2),
                "operating_cash_flow": round(profit * 1.1, 2),
                "capex": round(rev * 0.04, 2),
                "top5_customer_revenue_share_pct": 40.0,
                "top_customer_revenue_share_pct": 15.0,
                "contingent_liabilities": round(rev * 0.05, 2),
                "related_party_txn_value": round(rev * 0.02, 2),
            }
        )
        rev *= 1 + growth
        profit *= 1 + growth
    return rows


def subscription_rows(
    close_date: dt.date,
    *,
    qib: float = 30.0,
    nii: float = 20.0,
    retail: float = 8.0,
    overall: float = 22.0,
) -> list[dict[str, Any]]:
    observed = dt.datetime.combine(close_date, dt.time(17, 0), tzinfo=dt.timezone.utc)
    return [
        {
            "category": str(category),
            "observed_at": observed.isoformat(),
            "day_index": 3,
            "is_final": True,
            "subscription_times": value,
            "shares_offered": 10_000_000,
            "shares_bid_for": int(10_000_000 * value),
            "bid_amount_inr": value * 1_000_000_000,
        }
        for category, value in (
            (InvestorCategory.QIB, qib),
            (InvestorCategory.NII, nii),
            (InvestorCategory.RETAIL, retail),
            (InvestorCategory.OVERALL, overall),
        )
    ]


def peer_rows(count: int = 4, pe: float = 25.0, with_rationale: bool = True) -> list[dict[str, Any]]:
    return [
        {
            "name": f"Peer {i}",
            "pe": pe + i,
            "price_to_book": 3.0,
            "ev_to_ebitda": 14.0,
            "comparability_rationale": "Same industry, comparable scale." if with_rationale else None,
            "comparability_score": 0.8,
            "included": True,
        }
        for i in range(count)
    ]


def market_rows(as_of: dt.date) -> list[dict[str, Any]]:
    return [
        {
            "as_of_date": as_of.isoformat(),
            "nifty50_close": 23000,
            "nifty50_return_1m_pct": 2.0,
            "nifty50_return_3m_pct": 5.0,
            "sensex_return_1m_pct": 1.8,
            "india_vix": 13.5,
            "nifty_drawdown_from_52w_high_pct": -2.0,
            "realized_volatility_20d_pct": 11.0,
            "trailing_ipo_avg_listing_gain_pct": 18.0,
            "trailing_ipo_window_days": 180,
            "trailing_ipo_sample_size": 12,
        }
    ]


def make_ipo(
    session,
    *,
    name: str = "Test Issuer Limited",
    open_date: dt.date = dt.date(2026, 6, 1),
    issue_price: float = 500.0,
    status: IpoStatus = IpoStatus.CLOSED,
    include_financials: bool = True,
    include_subscriptions: bool = True,
    include_peers: bool = True,
    include_market: bool = True,
    include_gmp: bool = False,
    peer_pe: float = 25.0,
    qib: float = 30.0,
    shares_post: int = 100_000_000,
    listing_date: dt.date | None = None,
    extra: dict[str, Any] | None = None,
) -> Any:
    close_date = open_date + dt.timedelta(days=2)
    payload: dict[str, Any] = {
        "company_name": name,
        "symbol": "TEST",
        "sector": "Information Technology",
        "exchange": str(Exchange.BOTH),
        "status": str(status),
        "open_date": open_date.isoformat(),
        "close_date": close_date.isoformat(),
        "allotment_date": (close_date + dt.timedelta(days=2)).isoformat(),
        "listing_date": (listing_date or close_date + dt.timedelta(days=6)).isoformat(),
        "price_band_lower": issue_price * 0.95,
        "price_band_upper": issue_price,
        "issue_price": issue_price,
        "face_value": 10,
        "lot_size": 30,
        "reported_unit": "crore",
        "total_issue_size_inr": 1000.0,
        "fresh_issue_inr": 600.0,
        "ofs_inr": 400.0,
        "shares_outstanding_post_issue": shares_post,
        "promoter_holding_pre_pct": 80.0,
        "promoter_holding_post_pct": 60.0,
        "lead_managers": ["Test Capital"],
        "registrar": "Test Registrar",
        "objects_of_issue": ["Capital expenditure", "Repayment of borrowings"],
        "source": source_block(),
    }
    if include_financials:
        payload["financials"] = financial_rows()
    if include_subscriptions:
        payload["subscriptions"] = subscription_rows(close_date, qib=qib)
    if include_peers:
        payload["peers"] = peer_rows(pe=peer_pe)
    if include_market:
        payload["market_data"] = market_rows(close_date)
    if include_gmp:
        payload["gmp_observations"] = [
            {
                "observed_at": dt.datetime.combine(
                    close_date, dt.time(20, 0), tzinfo=dt.timezone.utc
                ).isoformat(),
                "gmp_inr": issue_price * 0.12,
                "source_name": "unofficial aggregator",
            }
        ]
    if extra:
        payload.update(extra)

    summary = ingest_bundle(session, payload)
    session.commit()
    from app.models import Ipo

    return session.get(Ipo, summary["ipo_id"])


def as_of_for(ipo) -> dt.datetime:
    from app.ml.dataset import default_as_of

    return default_as_of(ipo)


def analysis_for(session, ipo):
    from app.analysis.context import build_context
    from app.analysis.evidence import run_full_analysis

    return run_full_analysis(build_context(session, ipo, as_of_for(ipo)))
