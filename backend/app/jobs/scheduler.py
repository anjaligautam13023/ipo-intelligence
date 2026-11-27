from __future__ import annotations

from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.core.config import settings
from app.core.logging import get_logger
from app.jobs import tasks

log = get_logger(__name__)

_scheduler: BackgroundScheduler | None = None

#: Cron schedule for each job, in the configured timezone. `coalesce` and
#: `max_instances=1` mean a missed run does not pile up duplicate executions.
SCHEDULE: tuple[tuple[str, dict[str, Any]], ...] = (
    ("discover_ipos", {"hour": 7, "minute": 10}),
    ("refresh_market_data", {"hour": 18, "minute": 30}),
    ("refresh_subscriptions", {"hour": "11-20", "minute": "0,30"}),
    ("refresh_gmp", {"hour": "11-20", "minute": 15}),
    ("fetch_listing_results", {"hour": 16, "minute": 15}),
    ("generate_predictions", {"hour": 20, "minute": 0}),
    ("learning_cycle", {"hour": 21, "minute": 0}),
)


def start_scheduler() -> BackgroundScheduler | None:
    """Start the background scheduler when enabled by configuration."""
    global _scheduler
    if not settings.enable_scheduler:
        log.info("Scheduler disabled (ENABLE_SCHEDULER is false); jobs run on demand only.")
        return None
    if _scheduler is not None:
        return _scheduler

    scheduler = BackgroundScheduler(timezone=settings.scheduler_timezone)
    for name, cron in SCHEDULE:
        job = tasks.JOBS[name]
        scheduler.add_job(
            job,
            trigger=CronTrigger(**cron, timezone=settings.scheduler_timezone),
            id=name,
            name=name,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=3600,
            replace_existing=True,
        )
    scheduler.start()
    _scheduler = scheduler
    log.info("Scheduler started with %d job(s) in %s", len(SCHEDULE), settings.scheduler_timezone)
    return scheduler


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def describe_schedule() -> list[dict[str, Any]]:
    out = []
    for name, cron in SCHEDULE:
        entry: dict[str, Any] = {"job": name, "cron": cron, "next_run": None}
        if _scheduler is not None:
            job = _scheduler.get_job(name)
            if job is not None and job.next_run_time is not None:
                entry["next_run"] = job.next_run_time.isoformat()
        out.append(entry)
    return out
