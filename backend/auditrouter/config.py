"""Environment-driven settings. Everything has a dev-friendly default."""
from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


class Settings:
    data_dir: Path = Path(_env("AUDITROUTER_DATA_DIR", str(BACKEND_DIR / "data")))
    database_url: str = _env(
        "DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'data' / 'auditrouter.db'}"
    )
    presets_dir: Path = Path(_env("AUDITROUTER_PRESETS_DIR", str(REPO_DIR / "presets")))

    anthropic_api_key: str | None = os.environ.get("ANTHROPIC_API_KEY")
    model_extract: str = _env("AUDITROUTER_MODEL_EXTRACT", "claude-opus-4-8")
    model_match: str = _env("AUDITROUTER_MODEL_MATCH", "claude-sonnet-4-6")
    model_classify: str = _env("AUDITROUTER_MODEL_CLASSIFY", "claude-opus-4-8")
    match_concurrency: int = int(_env("AUDITROUTER_MATCH_CONCURRENCY", "8"))

    stripe_secret_key: str | None = os.environ.get("STRIPE_SECRET_KEY")
    stripe_webhook_secret: str | None = os.environ.get("STRIPE_WEBHOOK_SECRET")
    stripe_price_id: str | None = os.environ.get("STRIPE_PRICE_ID")
    dev_bypass_payment: bool = _env("AUDITROUTER_DEV_BYPASS_PAYMENT", "0") == "1"
    public_base_url: str = _env("AUDITROUTER_PUBLIC_BASE_URL", "http://localhost:3000")

    upload_chunk_size: int = 8 * 1024 * 1024


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
