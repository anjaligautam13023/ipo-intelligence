from __future__ import annotations

import datetime as dt

import pytest

from app.core.enums import SourceType, VerificationStatus
from app.core.errors import DuplicateRecord, SourceNotConfigured, ValidationFailed
from app.sources import registry
from app.sources.base import Capability
from app.sources.csv_import import CsvImportAdapter
from app.sources.derived import trailing_ipo_regime
from app.sources.ingest import ipo_slug, unit_multiplier, upsert_ipo
from tests.conftest import make_ipo, source_block

CRORE = 10_000_000


class TestRegistry:
    def test_manual_and_csv_are_always_configured(self):
        assert registry.get("manual_entry").is_configured()
        assert registry.get("csv_import").is_configured()

    def test_network_adapters_ship_disabled(self):
        for name in ("exchange_feed", "market_data_feed", "gmp_feed"):
            adapter = registry.get(name)
            assert adapter.requires_credentials
            assert adapter.is_configured() is False
            assert adapter.terms_note

    def test_unconfigured_adapter_raises_instead_of_returning_data(self, session):
        adapter = registry.get("exchange_feed")
        with pytest.raises(SourceNotConfigured) as excinfo:
            adapter.discover(session)
        assert "not configured" in excinfo.value.message

    def test_unsupported_capability_raises(self, session):
        adapter = registry.get("rhp_document")
        with pytest.raises(SourceNotConfigured):
            adapter.discover(session)

    def test_coverage_reports_gaps_honestly(self):
        coverage = registry.capability_coverage()
        assert coverage[Capability.DISCOVER.value]["available"] is False
        assert coverage[Capability.DISCOVER.value]["note"]
        assert coverage[Capability.FINANCIALS.value]["available"] is True

    def test_describe_exposes_trust_tier(self):
        described = {d["name"]: d for d in registry.describe_all()}
        assert described["manual_entry"]["trust_tier"] > described["gmp_feed"]["trust_tier"]

    def test_probe_reports_disabled_network(self):
        adapter = registry.get("market_data_feed")
        result = adapter.probe()
        assert result["reachable"] is False
        assert "disabled" in result["reason"].lower()


class TestIngest:
    def test_slug_is_stable(self):
        assert ipo_slug("Example Issuer Limited", dt.date(2026, 6, 1)) == (
            "example-issuer-limited-2026-06-01"
        )

    def test_duplicate_payload_updates_rather_than_duplicating(self, session):
        ipo = make_ipo(session)
        again = make_ipo(session, name=ipo.company_name, open_date=ipo.open_date)
        assert again.id == ipo.id

    def test_duplicate_can_be_refused_explicitly(self, session):
        ipo = make_ipo(session)
        with pytest.raises(DuplicateRecord):
            upsert_ipo(
                session,
                {
                    "company_name": ipo.company_name,
                    "open_date": ipo.open_date.isoformat(),
                    "source": source_block(),
                },
                allow_update=False,
            )

    def test_unit_conversion(self):
        assert unit_multiplier("crore") == 10_000_000
        assert unit_multiplier("lakh") == 100_000
        assert unit_multiplier(None) == 1

    def test_unknown_unit_is_rejected(self):
        with pytest.raises(ValidationFailed):
            unit_multiplier("bushels")

    def test_money_fields_are_stored_in_absolute_rupees(self, session):
        ipo = make_ipo(session)
        assert float(ipo.total_issue_size_inr) == pytest.approx(1000 * CRORE)

    def test_provenance_is_written_for_every_field(self, session):
        ipo = make_ipo(session)
        from app.models import IpoSource

        rows = session.query(IpoSource).filter(IpoSource.ipo_id == ipo.id).all()
        assert rows
        paths = {r.field_path for r in rows}
        assert "ipo.issue_price" in paths
        assert all(r.retrieved_at is not None for r in rows)

    def test_gmp_is_always_stored_unofficial(self, session):
        ipo = make_ipo(session, include_gmp=True)
        from app.models import IpoGmpObservation, IpoSource

        observations = session.query(IpoGmpObservation).all()
        assert observations and all(o.is_unofficial for o in observations)
        gmp_sources = (
            session.query(IpoSource)
            .filter(IpoSource.source_type == str(SourceType.UNOFFICIAL_GMP))
            .all()
        )
        assert gmp_sources
        assert all(
            s.verification_status == str(VerificationStatus.UNVERIFIED) for s in gmp_sources
        )

    def test_peer_without_rationale_is_marked_excluded_on_write(self, session):
        from app.sources.ingest import add_peers

        ipo = make_ipo(session, include_peers=False)
        add_peers(
            session,
            ipo,
            [{"name": "Vague Peer", "pe": 30}],
            {"source_type": str(SourceType.RHP)},
        )
        session.flush()
        peer = ipo.peers[0]
        assert peer.included is False
        assert peer.exclusion_reason

    def test_risk_without_a_url_is_analytical_not_sourced(self, session):
        from app.sources.ingest import add_risk_factors

        ipo = make_ipo(session)
        add_risk_factors(
            session,
            ipo,
            [{"category": "legal", "title": "Pending litigation", "severity": "medium"}],
            {"source_type": str(SourceType.RHP), "source_name": "RHP"},
        )
        session.flush()
        assert ipo.risk_factors[0].evidence_kind == "analytical"

    def test_unknown_investor_category_is_rejected(self, session):
        from app.sources.ingest import add_subscriptions

        ipo = make_ipo(session)
        with pytest.raises(ValidationFailed):
            add_subscriptions(
                session,
                ipo,
                [{"category": "aliens", "subscription_times": 2.0}],
                {"source_type": str(SourceType.EXCHANGE_NSE)},
            )

    def test_subscription_times_derived_from_share_counts(self, session):
        from app.sources.ingest import add_subscriptions

        ipo = make_ipo(session, include_subscriptions=False)
        add_subscriptions(
            session,
            ipo,
            [
                {
                    "category": "qib",
                    "observed_at": dt.datetime(2026, 6, 3, tzinfo=dt.timezone.utc).isoformat(),
                    "shares_offered": 1000,
                    "shares_bid_for": 2500,
                }
            ],
            {"source_type": str(SourceType.EXCHANGE_NSE)},
        )
        session.flush()
        from app.models import IpoSubscription

        row = session.query(IpoSubscription).filter(IpoSubscription.ipo_id == ipo.id).one()
        assert row.subscription_times == pytest.approx(2.5)

    def test_bad_date_is_rejected(self, session):
        with pytest.raises(ValidationFailed):
            upsert_ipo(
                session,
                {
                    "company_name": "Bad Date Limited",
                    "open_date": "not-a-date",
                    "source": source_block(),
                },
            )

    def test_company_name_is_required(self, session):
        with pytest.raises(ValidationFailed):
            upsert_ipo(session, {"company_name": "", "source": source_block()})

    def test_unknown_source_type_is_rejected(self, session):
        with pytest.raises(ValidationFailed):
            upsert_ipo(
                session,
                {"company_name": "Odd Source Limited", "source": {"source_type": "astrology"}},
            )


class TestCsvImport:
    def test_ipos_csv_round_trip(self, session):
        adapter = CsvImportAdapter()
        csv_text = (
            "company_name,open_date,close_date,issue_price,lot_size,sector\n"
            "Csv Issuer One Limited,2026-05-04,2026-05-06,250,60,Pharmaceuticals\n"
            "Csv Issuer Two Limited,2026-05-18,2026-05-20,480,30,Capital Goods\n"
        )
        result = adapter.load(session, kind="ipos", text=csv_text)
        session.commit()
        assert result.created == 2
        assert result.skipped == 0

    def test_bad_row_is_skipped_and_reported(self, session):
        adapter = CsvImportAdapter()
        csv_text = (
            "company_name,open_date\n"
            "Good Issuer Limited,2026-05-04\n"
            ",2026-05-18\n"
        )
        result = adapter.load(session, kind="ipos", text=csv_text)
        session.commit()
        assert result.created == 1
        assert result.skipped == 1
        assert result.messages

    def test_child_rows_need_a_resolvable_ipo(self, session):
        adapter = CsvImportAdapter()
        csv_text = "ipo_slug,fiscal_year,revenue\nno-such-ipo,FY2026,100\n"
        result = adapter.load(session, kind="financials", text=csv_text)
        assert result.created == 0
        assert result.skipped == 1

    def test_unknown_kind_is_rejected(self, session):
        with pytest.raises(ValidationFailed):
            CsvImportAdapter().load(session, kind="horoscopes", text="a\n1\n")

    def test_empty_csv_is_rejected(self, session):
        with pytest.raises(ValidationFailed):
            CsvImportAdapter().load(session, kind="ipos", text="company_name\n")

    def test_collection_log_is_written(self, session):
        from app.models import DataCollectionLog

        CsvImportAdapter().load(
            session, kind="ipos", text="company_name,open_date\nLogged Limited,2026-07-01\n"
        )
        session.commit()
        logs = session.query(DataCollectionLog).all()
        assert logs
        assert logs[-1].status == "success"
        assert logs[-1].records_created == 1

    def test_failure_is_logged(self, session):
        from app.models import DataCollectionLog

        with pytest.raises(ValidationFailed):
            CsvImportAdapter().load(session, kind="ipos", text="")
        logs = session.query(DataCollectionLog).all()
        failures = [log for log in logs if log.status == "failed"]
        assert failures
        assert failures[-1].error_type == "ValidationFailed"
        assert failures[-1].message


class TestDerivedRegime:
    def test_regime_uses_only_earlier_verified_listings(self, session):
        from seed.synthetic_history import generate

        generate(session, count=20, seed=31337)
        session.commit()
        from app.models import IpoActualResult

        latest = max(
            session.query(IpoActualResult).all(), key=lambda r: r.listing_date
        )
        stats = trailing_ipo_regime(session, latest.listing_date)
        assert stats["sample_size"] >= 1
        assert stats["average_open_gain_pct"] is not None

    def test_regime_is_empty_before_any_listing(self, session):
        stats = trailing_ipo_regime(session, dt.date(2020, 1, 1))
        assert stats["sample_size"] == 0
        assert stats["average_open_gain_pct"] is None
