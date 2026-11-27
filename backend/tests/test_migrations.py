from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

BACKEND = Path(__file__).resolve().parents[1]

REQUIRED_TABLES = {
    "ipos",
    "ipo_financials",
    "ipo_subscriptions",
    "ipo_valuations",
    "ipo_market_data",
    "ipo_risk_factors",
    "ipo_sources",
    "ipo_predictions",
    "ipo_prediction_snapshots",
    "ipo_actual_results",
    "ipo_prediction_errors",
    "model_versions",
    "model_training_runs",
    "model_performance",
    "factor_weights",
    "data_collection_logs",
}


def _alembic(db_path: Path, *args: str) -> subprocess.CompletedProcess:
    env = {
        **dict(__import__("os").environ),
        "DATABASE_URL": f"sqlite+pysqlite:///{db_path.as_posix()}",
        "PYTHONPATH": str(BACKEND),
    }
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


@pytest.fixture
def migration_db(tmp_path: Path) -> Path:
    return tmp_path / "migrations.db"


class TestMigrations:
    def test_upgrade_creates_every_required_table(self, migration_db: Path):
        result = _alembic(migration_db, "upgrade", "head")
        assert result.returncode == 0, result.stderr
        engine = create_engine(f"sqlite+pysqlite:///{migration_db.as_posix()}")
        tables = set(inspect(engine).get_table_names())
        engine.dispose()
        missing = REQUIRED_TABLES - tables
        assert not missing, f"missing tables: {sorted(missing)}"

    def test_downgrade_then_upgrade_is_clean(self, migration_db: Path):
        assert _alembic(migration_db, "upgrade", "head").returncode == 0
        down = _alembic(migration_db, "downgrade", "base")
        assert down.returncode == 0, down.stderr
        engine = create_engine(f"sqlite+pysqlite:///{migration_db.as_posix()}")
        tables = set(inspect(engine).get_table_names())
        engine.dispose()
        assert not (REQUIRED_TABLES & tables)
        assert _alembic(migration_db, "upgrade", "head").returncode == 0

    def test_models_match_the_migration(self, migration_db: Path):
        """A model change without a migration must fail this test."""
        assert _alembic(migration_db, "upgrade", "head").returncode == 0
        result = _alembic(migration_db, "check")
        assert result.returncode == 0, (
            "Models and migrations have drifted. Run "
            "`alembic revision --autogenerate -m '<change>'`.\n" + result.stdout + result.stderr
        )

    def test_provenance_and_prediction_links_exist(self, migration_db: Path):
        assert _alembic(migration_db, "upgrade", "head").returncode == 0
        engine = create_engine(f"sqlite+pysqlite:///{migration_db.as_posix()}")
        inspector = inspect(engine)
        prediction_fks = {
            fk["referred_table"] for fk in inspector.get_foreign_keys("ipo_predictions")
        }
        engine.dispose()
        assert {"ipo_prediction_snapshots", "model_versions", "ipos"} <= prediction_fks
