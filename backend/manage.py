#!/usr/bin/env python
"""Operational CLI: schema, seeding, jobs, training and backtesting.

Run `python manage.py --help` for the command list.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from app.core.enums import PredictionTarget
from app.core.logging import configure_logging, get_logger
from app.db import engine, session_scope
from app.models import Base

log = get_logger(__name__)


def cmd_create_tables(args: argparse.Namespace) -> dict[str, Any]:
    """Create tables directly from the models. Prefer `alembic upgrade head` in production."""
    Base.metadata.create_all(engine)
    return {"tables": sorted(Base.metadata.tables)}


def cmd_drop_tables(args: argparse.Namespace) -> dict[str, Any]:
    if not args.yes:
        return {"aborted": True, "reason": "Pass --yes to confirm dropping every table."}
    Base.metadata.drop_all(engine)
    return {"dropped": True}


def cmd_seed_weights(args: argparse.Namespace) -> dict[str, Any]:
    from seed.factor_weights import seed_factor_weights

    with session_scope() as session:
        return {"rows_written": seed_factor_weights(session)}


def cmd_seed_synthetic(args: argparse.Namespace) -> dict[str, Any]:
    from seed.synthetic_history import generate

    with session_scope() as session:
        result = generate(session, count=args.count, seed=args.seed)
    result.pop("slugs", None)
    return result


def cmd_run_job(args: argparse.Namespace) -> dict[str, Any]:
    from app.jobs import tasks

    job = tasks.JOBS.get(args.job)
    if job is None:
        return {"error": f"unknown job {args.job!r}", "available": sorted(tasks.JOBS)}
    return job()


def cmd_predict(args: argparse.Namespace) -> dict[str, Any]:
    from app.prediction.service import generate_for_slug

    with session_scope() as session:
        outcome = generate_for_slug(session, args.slug, target=args.target)
        return outcome.as_dict()


def cmd_train(args: argparse.Namespace) -> dict[str, Any]:
    from app.ml.pipeline import train_target

    with session_scope() as session:
        return train_target(session, args.target).as_dict()


def cmd_backtest(args: argparse.Namespace) -> dict[str, Any]:
    from app.ml.backtest import run_backtest

    with session_scope() as session:
        report = run_backtest(session, args.target, use_gmp=args.use_gmp).as_dict()
    if not args.include_points:
        report.pop("points", None)
        report.pop("skipped", None)
    return report


def cmd_gmp_contribution(args: argparse.Namespace) -> dict[str, Any]:
    from app.ml.backtest import compare_gmp_contribution

    with session_scope() as session:
        return compare_gmp_contribution(session, args.target)


def cmd_learn(args: argparse.Namespace) -> dict[str, Any]:
    from app.learning.loop import verify_and_learn

    with session_scope() as session:
        return verify_and_learn(session)


def cmd_calibration(args: argparse.Namespace) -> dict[str, Any]:
    from app.prediction.calibration import load_calibration

    with session_scope() as session:
        return load_calibration(session, args.target).as_dict()


def cmd_sources(args: argparse.Namespace) -> dict[str, Any]:
    from app.sources import registry

    return {"adapters": registry.describe_all(), "coverage": registry.capability_coverage()}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="manage.py", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("create-tables", help="Create tables from the models").set_defaults(
        func=cmd_create_tables
    )

    drop = sub.add_parser("drop-tables", help="Drop every table")
    drop.add_argument("--yes", action="store_true")
    drop.set_defaults(func=cmd_drop_tables)

    sub.add_parser("seed-weights", help="Write the starting factor weights").set_defaults(
        func=cmd_seed_weights
    )

    synth = sub.add_parser(
        "seed-synthetic",
        help="Generate clearly marked synthetic listed IPOs for testing the pipeline",
    )
    synth.add_argument("--count", type=int, default=140)
    synth.add_argument("--seed", type=int, default=20260101)
    synth.set_defaults(func=cmd_seed_synthetic)

    job = sub.add_parser("run-job", help="Run one scheduled job now")
    job.add_argument("job")
    job.set_defaults(func=cmd_run_job)

    predict = sub.add_parser("predict", help="Generate a prediction for one IPO slug")
    predict.add_argument("slug")
    predict.add_argument("--target", default=str(PredictionTarget.LISTING_OPEN_GAIN))
    predict.set_defaults(func=cmd_predict)

    train = sub.add_parser("train", help="Train and conditionally promote an ML model")
    train.add_argument("--target", default=str(PredictionTarget.LISTING_OPEN_GAIN))
    train.set_defaults(func=cmd_train)

    back = sub.add_parser("backtest", help="Walk-forward backtest of the transparent model")
    back.add_argument("--target", default=str(PredictionTarget.LISTING_OPEN_GAIN))
    back.add_argument("--use-gmp", action="store_true")
    back.add_argument("--include-points", action="store_true")
    back.set_defaults(func=cmd_backtest)

    gmp = sub.add_parser("gmp-contribution", help="Measure the GMP signal's contribution")
    gmp.add_argument("--target", default=str(PredictionTarget.LISTING_OPEN_GAIN))
    gmp.set_defaults(func=cmd_gmp_contribution)

    sub.add_parser("learn", help="Run the full learning cycle").set_defaults(func=cmd_learn)

    cal = sub.add_parser("calibration", help="Show the current calibration")
    cal.add_argument("--target", default=str(PredictionTarget.LISTING_OPEN_GAIN))
    cal.set_defaults(func=cmd_calibration)

    sub.add_parser("sources", help="List adapters and capability coverage").set_defaults(
        func=cmd_sources
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    result = args.func(args)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
