from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models import FactorWeight
from app.scoring.factors import DEFAULT_WEIGHT_SET, SEED_WEIGHT_RATIONALE, SEED_WEIGHTS

log = get_logger(__name__)


def seed_factor_weights(session: Session, weight_set: str = DEFAULT_WEIGHT_SET) -> int:
    """Record the starting factor weights with `empirically_validated` set to false.

    Writing them down makes the configuration auditable and gives the backtest
    something concrete to supersede once it has enough outcomes to justify a change.
    """
    written = 0
    for key, weight in SEED_WEIGHTS.items():
        existing = session.scalars(
            select(FactorWeight).where(
                FactorWeight.weight_set == weight_set, FactorWeight.factor_key == key
            )
        ).first()
        if existing is not None:
            continue
        session.add(
            FactorWeight(
                weight_set=weight_set,
                factor_key=key,
                weight=weight,
                is_active=True,
                empirically_validated=False,
                rationale=SEED_WEIGHT_RATIONALE.get(key),
                effective_from=dt.datetime.now(dt.timezone.utc),
            )
        )
        written += 1
    session.flush()
    log.info("Seeded %d factor weight row(s) for set %s", written, weight_set)
    return written
