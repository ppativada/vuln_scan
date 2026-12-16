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

    # Source indexing (Milestone 2). The PHP extractor only parses code; it never runs it.
    php_binary: str = "php"
    php_extractor_path: Path = (
        Path(__file__).resolve().parents[2] / "php-indexer" / "bin" / ("argus-extract.php")
    )
    php_extractor_memory_limit: str = "1024M"
    # Files per extractor process, and wall-clock limit for one batch.
    index_batch_size: int = 200
    index_batch_timeout_seconds: int = 300
    index_max_file_bytes: int = 2 * 1024**2
    index_max_files: int = 60_000
    index_timeout_seconds: int = 3 * 3600
    # Queue an indexing job automatically after a successful ingestion.
    index_after_ingest: bool = True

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

    @property
    def extraction_cache_dir(self) -> Path:
        return self.storage_root / "index-cache"


@lru_cache
def get_settings() -> Settings:
    return Settings()
