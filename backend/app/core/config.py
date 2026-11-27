from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", REPO_ROOT / "backend" / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Indian Mainboard IPO Intelligence Platform"
    environment: str = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://ipo:ipo@localhost:5432/ipo_intelligence"
    sql_echo: bool = False

    api_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:3000"

    upload_dir: Path = REPO_ROOT / "data" / "uploads"
    artifact_dir: Path = REPO_ROOT / "data" / "models"

    enable_scheduler: bool = False
    scheduler_timezone: str = "Asia/Kolkata"

    # Outbound HTTP. Every network adapter is disabled unless explicitly enabled,
    # so a fresh checkout can never silently scrape a site whose terms forbid it.
    allow_network_adapters: bool = False
    http_timeout_seconds: float = 20.0
    http_user_agent: str = "ipo-intelligence/0.1 (+contact configured by operator)"

    # Exchange / IPO data provider. There is no public NSE or BSE API this platform
    # may call, so there is no default endpoint and the adapter stays disabled until
    # the operator points it at a feed they are licensed to use.
    exchange_provider: str = "none"
    exchange_base_url: str | None = None
    exchange_api_key: str | None = None
    exchange_api_key_header: str = "Authorization"

    # Licensed market-data provider. No default endpoint is assumed to exist.
    market_data_provider: str = "none"
    market_data_base_url: str | None = None
    market_data_api_key: str | None = None

    gmp_provider: str = "none"
    gmp_base_url: str | None = None
    gmp_api_key: str | None = None

    # Minimum evidence completeness (0..1) below which no numeric prediction is issued.
    min_evidence_completeness: float = 0.55
    # Minimum verified listing outcomes before an ML model may be trained at all.
    min_training_observations: int = 100
    # Minimum improvement in out-of-sample MAE for an ML model to be promoted.
    ml_promotion_min_mae_gain: float = 0.5

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.upload_dir.mkdir(parents=True, exist_ok=True)
    s.artifact_dir.mkdir(parents=True, exist_ok=True)
    return s


settings = get_settings()
