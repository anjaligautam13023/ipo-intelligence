from __future__ import annotations

import datetime as dt

from app.core.errors import INSUFFICIENT_EVIDENCE_MESSAGE
from tests.conftest import make_ipo, source_block

PREFIX = "/api/v1"


def seed_history(session, count: int = 60) -> None:
    from seed.synthetic_history import generate

    generate(session, count=count, seed=5151)
    session.commit()


class TestMeta:
    def test_root(self, client):
        body = client.get("/").json()
        assert body["insufficient_evidence_message"] == INSUFFICIENT_EVIDENCE_MESSAGE

    def test_health(self, client):
        assert client.get("/health").json()["status"] == "ok"

    def test_admin_health(self, client):
        body = client.get(f"{PREFIX}/admin/health").json()
        assert body["database"] == "ok"
        assert body["network_adapters_enabled"] is False

    def test_openapi_is_served(self, client):
        schema = client.get("/openapi.json").json()
        assert schema["info"]["title"]
        assert f"{PREFIX}/ipos" in schema["paths"]


class TestDashboard:
    def test_empty_dashboard_states_it_has_no_accuracy(self, client):
        body = client.get(f"{PREFIX}/dashboard").json()
        assert body["ipos"]["tracked_mainboard"] == 0
        assert body["learning"]["mae"] is None
        assert "no measured accuracy" in body["learning"]["note"]
        assert body["model"]["calibration_available"] is False

    def test_counts_reflect_the_data(self, client, session):
        make_ipo(session)
        body = client.get(f"{PREFIX}/dashboard").json()
        assert body["ipos"]["tracked_mainboard"] == 1
        assert body["data"]["provenance_rows"] > 0

    def test_upcoming(self, client, session):
        make_ipo(session)
        assert isinstance(client.get(f"{PREFIX}/dashboard/upcoming").json(), list)


class TestIpoEndpoints:
    def test_list_and_filter(self, client, session):
        make_ipo(session, name="Alpha Issuer Limited")
        make_ipo(session, name="Beta Issuer Limited", open_date=dt.date(2026, 7, 1))
        body = client.get(f"{PREFIX}/ipos").json()
        assert body["total"] == 2
        filtered = client.get(f"{PREFIX}/ipos", params={"search": "alpha"}).json()
        assert filtered["total"] == 1

    def test_filter_by_status(self, client, session):
        make_ipo(session)
        body = client.get(f"{PREFIX}/ipos", params={"status": "closed"}).json()
        assert body["total"] == 1
        empty = client.get(f"{PREFIX}/ipos", params={"status": "upcoming"}).json()
        assert empty["total"] == 0

    def test_detail_includes_sources_count(self, client, session):
        ipo = make_ipo(session)
        body = client.get(f"{PREFIX}/ipos/{ipo.slug}").json()
        assert body["company_name"] == ipo.company_name
        assert body["source_count"] > 0

    def test_detail_404(self, client):
        response = client.get(f"{PREFIX}/ipos/nope")
        assert response.status_code == 404
        assert response.json()["error"] == "not_found"

    def test_analysis_exposes_formulas(self, client, session):
        ipo = make_ipo(session)
        body = client.get(f"{PREFIX}/ipos/{ipo.slug}/analysis").json()
        metrics = body["analysis"]["blocks"]["valuation"]["metrics"]
        assert metrics["post_issue_pe"]["formula"]
        assert body["scoring"]["factors"]

    def test_sources_listing(self, client, session):
        ipo = make_ipo(session)
        rows = client.get(f"{PREFIX}/ipos/{ipo.slug}/sources").json()
        assert rows
        assert all("source_type" in row for row in rows)

    def test_gmp_endpoint_is_labelled(self, client, session):
        ipo = make_ipo(session, include_gmp=True)
        body = client.get(f"{PREFIX}/ipos/{ipo.slug}/gmp").json()
        assert body["extras"]["is_unofficial"] is True

    def test_sectors(self, client, session):
        make_ipo(session)
        assert "Information Technology" in client.get(f"{PREFIX}/ipos/sectors").json()


class TestPredictionEndpoints:
    def test_refusal_is_a_200_with_the_standard_message(self, client, session):
        ipo = make_ipo(session)
        response = client.post(f"{PREFIX}/predictions/{ipo.slug}")
        assert response.status_code == 200
        body = response.json()
        assert body["produced"] is False
        assert body["message"] == INSUFFICIENT_EVIDENCE_MESSAGE
        assert body["prediction"]["base_gain_pct"] is None
        assert body["refusal_reason"]

    def test_prediction_with_history(self, client, session):
        seed_history(session)
        ipo = make_ipo(session, name="Api Issuer Limited")
        body = client.post(f"{PREFIX}/predictions/{ipo.slug}").json()
        assert body["produced"] is True
        assert body["prediction"]["base_gain_pct"] is not None
        assert body["calibration"]["available"] is True

    def test_explain_returns_the_full_derivation(self, client, session):
        seed_history(session)
        ipo = make_ipo(session, name="Explain Issuer Limited")
        created = client.post(f"{PREFIX}/predictions/{ipo.slug}").json()
        prediction_id = created["prediction"]["id"]
        body = client.get(f"{PREFIX}/predictions/by-id/{prediction_id}/explain").json()
        assert body["basic_formula"].startswith("listing_gain_pct")
        assert body["formula_trace"]
        assert body["snapshot"]["input_hash"]
        assert body["snapshot"]["feature_vector"]
        assert body["model"]["label"]

    def test_latest_404_without_a_prediction(self, client, session):
        ipo = make_ipo(session)
        assert client.get(f"{PREFIX}/predictions/{ipo.slug}/latest").status_code == 404

    def test_history_is_listed(self, client, session):
        ipo = make_ipo(session)
        client.post(f"{PREFIX}/predictions/{ipo.slug}")
        rows = client.get(f"{PREFIX}/predictions/{ipo.slug}").json()
        assert len(rows) == 1

    def test_charge_overrides_change_the_net_figure(self, client, session):
        seed_history(session)
        ipo = make_ipo(session, name="Charges Issuer Limited")
        default = client.post(f"{PREFIX}/predictions/{ipo.slug}").json()
        override = client.post(
            f"{PREFIX}/predictions/{ipo.slug}",
            json={"charge_overrides": {"apply_capital_gains_tax": False}},
        ).json()
        assert default["produced"] and override["produced"]
        base = default["computation"]["scenarios"]["base"]
        other = override["computation"]["scenarios"]["base"]
        if float(base["gross_profit_per_lot_inr"]) > 0:
            assert float(other["net_profit_per_lot_inr"]) >= float(base["net_profit_per_lot_inr"])


class TestIngestEndpoints:
    def test_manual_ingest_requires_a_source_block(self, client):
        response = client.post(f"{PREFIX}/ingest/ipo", json={"company_name": "No Source Limited"})
        assert response.status_code == 422

    def test_manual_ingest_creates_an_ipo(self, client):
        payload = {
            "company_name": "Endpoint Issuer Limited",
            "open_date": "2026-08-03",
            "close_date": "2026-08-05",
            "issue_price": 300,
            "lot_size": 50,
            "source": source_block(),
        }
        body = client.post(f"{PREFIX}/ingest/ipo", json=payload).json()
        assert body["created"] == 1

    def test_verified_flag_requires_an_official_source(self, client, session):
        ipo = make_ipo(session)
        response = client.post(
            f"{PREFIX}/ingest/{ipo.slug}/actual-result",
            json={
                "exchange": "NSE",
                "listing_date": ipo.listing_date.isoformat(),
                "open_price": 600,
                "close_price": 610,
                "verified": True,
                "source": {"source_type": "unofficial_gmp", "source_name": "rumour"},
            },
        )
        assert response.status_code == 422

    def test_actual_result_is_recorded(self, client, session):
        ipo = make_ipo(session)
        body = client.post(
            f"{PREFIX}/ingest/{ipo.slug}/actual-result",
            json={
                "exchange": "NSE",
                "listing_date": ipo.listing_date.isoformat(),
                "open_price": 600,
                "close_price": 610,
                "verified": True,
                "source": {"source_type": "exchange_nse", "source_name": "NSE bhavcopy"},
            },
        ).json()
        assert body["actual_open_gain_pct"] == 20.0
        assert body["is_verified"] is True

    def test_unverified_result_says_it_is_excluded(self, client, session):
        ipo = make_ipo(session)
        body = client.post(
            f"{PREFIX}/ingest/{ipo.slug}/actual-result",
            json={
                "exchange": "NSE",
                "listing_date": ipo.listing_date.isoformat(),
                "open_price": 600,
                "verified": False,
                "source": {"source_type": "licensed_provider", "source_name": "provider"},
            },
        ).json()
        assert "excluded from training" in body["note"]

    def test_csv_upload(self, client):
        csv_text = "company_name,open_date,issue_price\nCsv Endpoint Limited,2026-09-01,120\n"
        response = client.post(
            f"{PREFIX}/ingest/csv",
            params={"kind": "ipos"},
            files={"file": ("ipos.csv", csv_text, "text/csv")},
        )
        assert response.status_code == 200
        assert response.json()["created"] == 1

    def test_non_pdf_document_is_rejected(self, client):
        response = client.post(
            f"{PREFIX}/ingest/document/extract",
            files={"file": ("not.pdf", b"hello", "application/pdf")},
        )
        assert response.status_code == 400


class TestSourceEndpoints:
    def test_adapter_listing_states_the_terms(self, client):
        body = client.get(f"{PREFIX}/sources").json()
        names = {a["name"] for a in body["adapters"]}
        assert {"manual_entry", "csv_import", "exchange_feed"} <= names
        assert "terms do not permit automated retrieval" in body["note"]

    def test_coverage(self, client):
        body = client.get(f"{PREFIX}/sources/coverage").json()
        assert body["discover"]["available"] is False

    def test_probe_of_a_disabled_adapter(self, client):
        body = client.post(f"{PREFIX}/sources/exchange_feed/probe").json()
        assert body["reachable"] is False

    def test_probe_of_a_non_network_adapter(self, client):
        body = client.post(f"{PREFIX}/sources/manual_entry/probe").json()
        assert body["reachable"] is None

    def test_logs(self, client, session):
        make_ipo(session)
        assert isinstance(client.get(f"{PREFIX}/sources/logs").json(), list)


class TestModelEndpoints:
    def test_factor_definitions_carry_the_caveat(self, client):
        body = client.get(f"{PREFIX}/models/factors").json()
        assert "not an empirically validated result" in body["weight_caveat"]
        assert len(body["factors"]) == 7

    def test_features_exclude_gmp_from_the_core(self, client):
        body = client.get(f"{PREFIX}/models/features").json()
        assert "gmp_latest_pct" not in body["core_features"]
        assert "gmp_latest_pct" in body["gmp_features"]

    def test_calibration_explains_the_gate(self, client):
        body = client.get(f"{PREFIX}/models/calibration").json()
        assert body["available"] is False
        assert "verified listing outcomes" in body["explanation"]

    def test_dataset_summary(self, client, session):
        seed_history(session, count=31)
        body = client.get(f"{PREFIX}/models/dataset").json()
        assert body["total_rows"] >= 30
        assert body["segments"]["sector"]

    def test_training_is_refused_below_the_threshold(self, client, session):
        seed_history(session, count=31)
        body = client.post(f"{PREFIX}/models/train").json()
        assert body["trained"] is False
        assert "are required before" in body["reason"]

    def test_backtest(self, client, session):
        seed_history(session)
        body = client.get(f"{PREFIX}/models/backtest").json()
        assert body["n_evaluated"] >= 1
        assert body["mae"] is not None

    def test_gmp_contribution_verdict(self, client, session):
        seed_history(session)
        body = client.get(f"{PREFIX}/models/gmp-contribution").json()
        assert body["verdict"] in {"gmp_helps", "gmp_does_not_help", "insufficient_data"}


class TestLearningEndpoints:
    def test_cycle_runs(self, client, session):
        seed_history(session, count=31)
        body = client.post(f"{PREFIX}/learning/cycle", params={"allow_retrain": False}).json()
        assert "evaluated_predictions" in body

    def test_summary_is_empty_without_outcomes(self, client):
        body = client.get(f"{PREFIX}/learning/summary").json()
        assert body["overall"]["n_observations"] == 0

    def test_predicted_vs_actual_is_a_list(self, client):
        assert client.get(f"{PREFIX}/learning/predicted-vs-actual").json() == []

    def test_pending_verification(self, client, session):
        make_ipo(session, open_date=dt.date(2026, 1, 5))
        assert isinstance(client.get(f"{PREFIX}/learning/pending-verification").json(), list)


class TestAdminEndpoints:
    def test_jobs_are_listed(self, client):
        body = client.get(f"{PREFIX}/admin/jobs").json()
        assert "generate_predictions" in body["jobs"]

    def test_unknown_job_is_404(self, client):
        assert client.post(f"{PREFIX}/admin/jobs/nope/run").status_code == 404

    def test_config_hides_secrets(self, client):
        body = client.get(f"{PREFIX}/admin/config").json()
        assert body["providers"]["exchange_api_key_configured"] is False
        assert "exchange_api_key" not in body["providers"]

    def test_factor_weights(self, client, session):
        from seed.factor_weights import seed_factor_weights

        seed_factor_weights(session)
        session.commit()
        body = client.get(f"{PREFIX}/admin/factor-weights").json()
        assert body["stored"]
        assert all(row["empirically_validated"] is False for row in body["stored"])
