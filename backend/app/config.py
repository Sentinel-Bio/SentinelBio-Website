"""Runtime configuration loaded from .env."""
import tempfile
from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    supabase_url: str
    supabase_anon_key: str
    supabase_service_role_key: str
    supabase_jwt_secret: str

    redis_url: str = "redis://localhost:6379"
    cors_origins: str = "http://localhost:5173"

    # Extra gene symbols for filename-based metadata inference (comma-separated).
    known_genes: str = ""

    # NCBI asks every Entrez client to identify itself; set a real contact address.
    ncbi_email: str = "sentinel-bio@example.com"
    # Optional: raises NCBI's rate limit from 3 to 10 requests/second.
    ncbi_api_key: str | None = None

    # Where project files (uploads, NCBI downloads, tool outputs) live on disk.
    # Accepts the legacy SENTINEL_FILES_DIR name as well as FILES_DIR.
    files_dir: str = Field(
        default="./data/files",
        validation_alias=AliasChoices("SENTINEL_FILES_DIR", "FILES_DIR"),
    )
    # The "tree pack": the whole tree of life as small static files (see app/taxpack), and the
    # NCBI taxonomy dump it is built from. Both can be rebuilt, so neither is precious.
    tree_pack_dir: str = "./data/treepack"
    taxdump_dir: str = "./data/taxdump"
    # Scratch space for multipart uploads that feed a tool run.
    upload_dir: str = Field(
        default_factory=tempfile.gettempdir,
        validation_alias=AliasChoices("SENTINEL_UPLOAD_DIR", "UPLOAD_DIR"),
    )

    # Job delivery backend for admin/taxon jobs (the `jobs` table).
    #   "postgres" → enqueue = just insert the row; a Postgres-polling worker
    #                (app.job_worker) claims it. No Redis required.
    #   "redis"    → enqueue via arq into Redis; app.worker (arq) runs it.
    # The job *records* always live in the `jobs` table either way — Redis only
    # ever acted as the delivery queue, so flipping this needs no schema change.
    job_backend: str = "postgres"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
