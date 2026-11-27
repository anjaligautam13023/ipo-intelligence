from __future__ import annotations

import datetime as dt
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import OPEN_FOR_PREDICTION, IpoStatus, PredictionTarget
from app.core.errors import PlatformError, SourceNotConfigured
from app.core.logging import get_logger
from app.db import session_scope
from app.learning.loop import verify_and_learn
from app.models import Ipo, IpoPrediction
from app.prediction.service import generate_prediction
from app.sources import registry
from app.sources.base import Capability
from app.sources.derived import refresh_all_pending

log = get_logger(__name__)


def _run(name: str, fn: Callable[[Session], dict[str, Any]]) -> dict[str, Any]:
    started = dt.datetime.now(dt.timezone.utc)
    try:
        with session_scope() as session:
            payload = fn(session)
    except PlatformError as exc:
        log.warning("Job %s failed: %s", name, exc.message)
        return {
            "job": name,
            "status": "failed",
            "error": exc.code,
            "message": exc.message,
            "detail": exc.detail,
            "started_at": started.isoformat(),
        }
    return {
        "job": name,
        "status": "success",
        "started_at": started.isoformat(),
        "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        **payload,
    }


def _each_configured(
    session: Session, capability: Capability, call: Callable[[Any], dict[str, Any]]
) -> dict[str, Any]:
    """Invoke every configured adapter for a capability, reporting the unconfigured ones."""
    adapters = registry.for_capability(capability, configured_only=True)
    if not adapters:
        declared = [a.name for a in registry.for_capability(capability, configured_only=False)]
        return {
            "skipped": True,
            "reason": f"No configured adapter provides {capability.value}.",
            "declared_adapters": declared,
            "remedy": "Configure a licensed feed, or supply the data manually or by CSV.",
        }
    results: list[dict[str, Any]] = []
    for adapter in adapters:
        try:
            results.append({"adapter": adapter.name, **call(adapter)})
        except SourceNotConfigured as exc:
            results.append({"adapter": adapter.name, "skipped": True, "reason": exc.message})
        except PlatformError as exc:
            results.append({"adapter": adapter.name, "failed": True, "reason": exc.message})
    return {"results": results}


def discover_ipos() -> dict[str, Any]:
    """Daily discovery of mainboard issues from whichever adapters are configured."""
    return _run(
        "discover_ipos",
        lambda session: _each_configured(
            session, Capability.DISCOVER, lambda a: a.discover(session).as_dict()
        ),
    )


def refresh_subscriptions() -> dict[str, Any]:
    """Pull subscription readings for issues that are open or just closed."""

    def body(session: Session) -> dict[str, Any]:
        targets = session.scalars(
            select(Ipo).where(
                Ipo.is_mainboard.is_(True),
                Ipo.status.in_([str(IpoStatus.OPEN), str(IpoStatus.CLOSED)]),
            )
        ).all()
        if not targets:
            return {"skipped": True, "reason": "No open or recently closed issues."}
        out = []
        for ipo in targets:
            out.append(
                {
                    "ipo": ipo.slug,
                    **_each_configured(
                        session,
                        Capability.SUBSCRIPTION,
                        lambda a, i=ipo: a.fetch_subscription(session, i.id).as_dict(),
                    ),
                }
            )
        return {"ipos": out}

    return _run("refresh_subscriptions", body)


def refresh_market_data() -> dict[str, Any]:
    """Daily market snapshot for issues that have not listed yet."""

    def body(session: Session) -> dict[str, Any]:
        pending = session.scalars(
            select(Ipo).where(
                Ipo.is_mainboard.is_(True), Ipo.status.not_in([str(IpoStatus.LISTED)])
            )
        ).all()
        feed = _each_configured(
            session,
            Capability.MARKET_DATA,
            lambda a: {
                "ipos": [a.fetch_market_data(session, i.id).as_dict() for i in pending]
            },
        )
        derived = refresh_all_pending(session)
        return {"provider": feed, "derived_trailing_regime": derived}

    return _run("refresh_market_data", body)


def refresh_gmp() -> dict[str, Any]:
    """Pull grey market premium readings, stored as unofficial sentiment only."""

    def body(session: Session) -> dict[str, Any]:
        targets = session.scalars(
            select(Ipo).where(Ipo.is_mainboard.is_(True), Ipo.status.in_(sorted(OPEN_FOR_PREDICTION)))
        ).all()
        if not targets:
            return {"skipped": True, "reason": "No issue is currently in a predictable state."}
        return {
            "ipos": [
                {
                    "ipo": ipo.slug,
                    **_each_configured(
                        session,
                        Capability.GMP,
                        lambda a, i=ipo: a.fetch_gmp(session, i.id).as_dict(),
                    ),
                }
                for ipo in targets
            ]
        }

    return _run("refresh_gmp", body)


def fetch_listing_results() -> dict[str, Any]:
    """On listing day, collect the day's prices for issues that have just listed."""

    def body(session: Session) -> dict[str, Any]:
        today = dt.date.today()
        targets = session.scalars(
            select(Ipo).where(
                Ipo.is_mainboard.is_(True),
                Ipo.listing_date.is_not(None),
                Ipo.listing_date <= today,
                Ipo.listing_date >= today - dt.timedelta(days=5),
            )
        ).all()
        if not targets:
            return {"skipped": True, "reason": "No issue listed in the last five days."}
        return {
            "ipos": [
                {
                    "ipo": ipo.slug,
                    **_each_configured(
                        session,
                        Capability.LISTING_RESULT,
                        lambda a, i=ipo: a.fetch_listing_result(session, i.id).as_dict(),
                    ),
                }
                for ipo in targets
            ]
        }

    return _run("fetch_listing_results", body)


def generate_predictions() -> dict[str, Any]:
    """Generate at most one prediction per IPO, target and day.

    The daily guard is what keeps the append-only prediction table from filling with
    duplicates when the scheduler runs more than once.
    """

    def body(session: Session) -> dict[str, Any]:
        today = dt.datetime.now(dt.timezone.utc).date()
        targets = session.scalars(
            select(Ipo).where(
                Ipo.is_mainboard.is_(True), Ipo.status.in_(sorted(OPEN_FOR_PREDICTION))
            )
        ).all()
        produced: list[dict[str, Any]] = []
        for ipo in targets:
            for target in PredictionTarget:
                existing = session.scalars(
                    select(IpoPrediction).where(
                        IpoPrediction.ipo_id == ipo.id, IpoPrediction.target == str(target)
                    )
                ).all()
                if any(p.prediction_timestamp.date() == today for p in existing):
                    produced.append(
                        {"ipo": ipo.slug, "target": str(target), "skipped": "already predicted today"}
                    )
                    continue
                outcome = generate_prediction(session, ipo, target=str(target))
                produced.append(
                    {
                        "ipo": ipo.slug,
                        "target": str(target),
                        "produced": outcome.produced,
                        "base_gain_pct": outcome.prediction.base_gain_pct,
                        "refusal_reason": outcome.refusal_reason,
                    }
                )
        return {"predictions": produced}

    return _run("generate_predictions", body)


def learning_cycle() -> dict[str, Any]:
    """Score verified outcomes, refresh model performance, retrain when warranted."""
    return _run("learning_cycle", lambda session: verify_and_learn(session))


JOBS: dict[str, Callable[[], dict[str, Any]]] = {
    "discover_ipos": discover_ipos,
    "refresh_subscriptions": refresh_subscriptions,
    "refresh_market_data": refresh_market_data,
    "refresh_gmp": refresh_gmp,
    "fetch_listing_results": fetch_listing_results,
    "generate_predictions": generate_predictions,
    "learning_cycle": learning_cycle,
}
