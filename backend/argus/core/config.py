"""Runtime configuration, loaded from environment variables (prefix ``ARGUS_``).

Nothing secret has a default here; see ``.env.example`` for every setting.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ARGUS_", env_file=".env", extra="ignore")

    environment: str = Field(default="development", description="development | test | production")
    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql+psycopg://argus:argus@localhost:5432/argus"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None

    storage_root: Path = Path("./data")

    # Repository ingestion policy
    git_allowed_hosts: list[str] = Field(
        default_factory=lambda: ["github.com", "gitlab.com", "bitbucket.org", "codeberg.org"]
    )
    # Only for local development and the test-suite: accept file:// and absolute paths.
    git_allow_local_sources: bool = False
    git_timeout_seconds: int = 600
    git_max_repo_bytes: int = 2 * 1024**3
    metadata_max_file_bytes: int = 1024**2

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    @property
    def broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def result_backend(self) -> str:
        return self.celery_result_backend or self.redis_url

    @property
    def git_cache_dir(self) -> Path:
        return self.storage_root / "git"

    @property
    def snapshot_dir(self) -> Path:
        return self.storage_root / "snapshots"


@lru_cache
def get_settings() -> Settings:
    return Settings()
