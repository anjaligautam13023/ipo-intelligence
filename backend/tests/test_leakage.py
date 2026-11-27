from __future__ import annotations

import datetime as dt

import pytest

from app.core.errors import LeakageDetected
from app.ml.dataset import build_feature_row, build_training_rows, default_as_of
from app.ml.pipeline import TRAIN_FRACTION, assert_no_leakage, build_dataset, chronological_split
from tests.conftest import make_ipo


def seed_history(session, count: int = 60) -> None:
    from seed.synthetic_history import generate

    generate(session, count=count, seed=909)
    session.commit()


class TestAsOfBoundary:
    def test_default_as_of_precedes_listing(self, session):
        ipo = make_ipo(session)
        as_of = default_as_of(ipo)
        assert as_of.date() < ipo.listing_date

    def test_as_of_on_listing_day_is_rejected(self, session):
        ipo = make_ipo(session)
        listing_moment = dt.datetime.combine(
            ipo.listing_date, dt.time.min, tzinfo=dt.timezone.utc
        )
        with pytest.raises(LeakageDetected):
            build_feature_row(session, ipo, listing_moment)

    def test_later_input_is_filtered_out_of_the_feature_row(self, session):
        """A reading published after `as_of` must not reach the features at all."""
        ipo = make_ipo(session, include_subscriptions=False)
        from app.sources.ingest import add_subscriptions

        add_subscriptions(
            session,
            ipo,
            [
                {
                    "category": "qib",
                    "observed_at": dt.datetime.combine(
                        ipo.listing_date - dt.timedelta(days=1),
                        dt.time(12, 0),
                        tzinfo=dt.timezone.utc,
                    ).isoformat(),
                    "subscription_times": 50.0,
                    "is_final": True,
                }
            ],
            {"source_type": "exchange_nse"},
        )
        session.commit()
        row = build_feature_row(
            session,
            ipo,
            dt.datetime.combine(ipo.close_date, dt.time.max, tzinfo=dt.timezone.utc),
        )
        assert row.features["qib_subscription_times"] is None

    def test_same_day_period_end_after_as_of_trips_the_guard(self, session):
        """A fiscal period that ends on the as-of date is not known mid-morning."""
        ipo = make_ipo(session, open_date=dt.date(2026, 3, 31))
        mid_morning = dt.datetime(2026, 3, 31, 9, 0, tzinfo=dt.timezone.utc)
        with pytest.raises(LeakageDetected) as excinfo:
            build_feature_row(session, ipo, mid_morning)
        assert "newer than as_of" in str(excinfo.value)

    def test_feature_row_records_its_newest_input(self, session):
        ipo = make_ipo(session)
        row = build_feature_row(session, ipo)
        assert row.max_input_observed_at is not None
        assert row.max_input_observed_at <= row.as_of

    def test_training_rows_skip_leaky_ipos_without_failing_the_build(self, session):
        seed_history(session, count=35)
        ipo = make_ipo(session, name="Leaky Issuer Limited")
        from app.sources.ingest import add_market_data

        add_market_data(
            session,
            ipo,
            [{"as_of_date": (ipo.listing_date + dt.timedelta(days=1)).isoformat(), "india_vix": 12}],
            {"source_type": "licensed_provider"},
        )
        session.commit()
        rows = build_training_rows(session)
        assert all(r.slug != ipo.slug for r in rows)
        assert rows


class TestChronologicalSplit:
    def test_dataset_is_time_ordered(self, session):
        seed_history(session)
        rows = build_training_rows(session)
        dataset = build_dataset(rows, "listing_open_gain_pct")
        assert dataset.dates == sorted(dataset.dates)

    def test_leakage_check_passes_on_a_clean_dataset(self, session):
        seed_history(session)
        dataset = build_dataset(build_training_rows(session), "listing_open_gain_pct")
        checks = assert_no_leakage(dataset)
        assert checks["chronological"] is True
        assert checks["checked_rows"] == len(dataset)

    def test_leakage_check_rejects_out_of_order_rows(self, session):
        seed_history(session)
        dataset = build_dataset(build_training_rows(session), "listing_open_gain_pct")
        dataset.dates[0], dataset.dates[-1] = dataset.dates[-1], dataset.dates[0]
        with pytest.raises(LeakageDetected):
            assert_no_leakage(dataset)

    def test_splits_do_not_overlap_in_time(self, session):
        seed_history(session)
        dataset = build_dataset(build_training_rows(session), "listing_open_gain_pct")
        train, validation, test = chronological_split(dataset)
        assert train.dates[-1] <= validation.dates[0]
        assert validation.dates[-1] <= test.dates[0]

    def test_split_sizes_follow_the_configured_fractions(self, session):
        seed_history(session)
        dataset = build_dataset(build_training_rows(session), "listing_open_gain_pct")
        train, validation, test = chronological_split(dataset)
        assert len(train) + len(validation) + len(test) == len(dataset)
        assert len(train) == int(len(dataset) * TRAIN_FRACTION)

    def test_no_ipo_appears_in_two_splits(self, session):
        seed_history(session)
        dataset = build_dataset(build_training_rows(session), "listing_open_gain_pct")
        train, validation, test = chronological_split(dataset)
        ids = [{r.ipo_id for r in part.rows} for part in (train, validation, test)]
        assert not (ids[0] & ids[1])
        assert not (ids[1] & ids[2])
        assert not (ids[0] & ids[2])


class TestTrainingDataHygiene:
    def test_unverified_outcomes_are_excluded(self, session):
        from app.core.enums import Exchange, SourceType
        from app.learning.verify import ListingQuote, record_actual_result

        ipo = make_ipo(session, name="Unverified Issuer Limited")
        record_actual_result(
            session,
            ipo,
            ListingQuote(
                exchange=str(Exchange.NSE),
                listing_date=ipo.listing_date,
                open_price=600,
                close_price=610,
                source_type=str(SourceType.LICENSED_PROVIDER),
                source_name="provider",
            ),
            verified=False,
        )
        session.commit()
        rows = build_training_rows(session)
        assert all(r.slug != ipo.slug for r in rows)

    def test_verified_outcomes_are_included(self, session):
        seed_history(session, count=31)
        rows = build_training_rows(session)
        assert len(rows) >= 30
        assert all(r.targets["listing_open_gain_pct"] is not None for r in rows)

    def test_fingerprint_changes_with_the_data(self, session):
        from app.ml.dataset import fingerprint

        seed_history(session, count=31)
        rows = build_training_rows(session)
        first = fingerprint(rows, "listing_open_gain_pct")
        assert first == fingerprint(rows, "listing_open_gain_pct")
        assert first != fingerprint(rows[:-1], "listing_open_gain_pct")
