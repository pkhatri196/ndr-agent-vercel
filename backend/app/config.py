"""All runtime settings come from environment variables (or a local .env file).

Where to put secrets:
  * Local dev  -> copy .env.example to .env in the project root and fill it in.
  * Vercel     -> Project Settings -> Environment Variables (same names).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env")


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _default_db_url() -> str:
    # Vercel's filesystem is read-only except /tmp; locally we keep a file in the repo.
    if os.getenv("VERCEL"):
        return "sqlite:////tmp/ndr.db"
    return f"sqlite:///{ROOT_DIR / 'ndr.db'}"


@dataclass(frozen=True)
class Settings:
    # Database: Postgres (Neon) in production, SQLite for local dev.
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL") or _default_db_url())

    # Mock TMS
    tms_base_url: str = field(default_factory=lambda: os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/"))
    tms_api_key: str = field(default_factory=lambda: os.getenv("TMS_API_KEY", ""))  # our own tenant key (poller, web chat)
    tms_rate_per_min: int = field(default_factory=lambda: _int("TMS_RATE_PER_MIN", 28))  # TMS allows 30; keep headroom
    tms_max_retries: int = field(default_factory=lambda: _int("TMS_MAX_RETRIES", 6))
    tms_retry_budget_s: int = field(default_factory=lambda: _int("TMS_RETRY_BUDGET_S", 90))
    tms_timeout_s: float = field(default_factory=lambda: float(os.getenv("TMS_TIMEOUT_S", "15")))

    # Test hooks used by the automated graders
    eval_hooks_enabled: bool = field(default_factory=lambda: _bool("EVAL_HOOKS_ENABLED", False))

    # Optional LLM (Groq free tier). Leave GROQ_API_KEY empty to run rules-only.
    groq_api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    groq_model: str = field(default_factory=lambda: os.getenv("GROQ_MODEL", "llama-3.1-8b-instant"))
    llm_enabled: bool = field(default_factory=lambda: _bool("LLM_ENABLED", True))

    # Public address of the app, used in customer chat links. Empty = Vercel's production URL on Vercel,
    # http://localhost:8000 locally (the console uses the address it is opened on).
    public_base_url: str = field(default_factory=lambda: os.getenv("PUBLIC_BASE_URL", "").rstrip("/"))

    # Automatic chat-link delivery when a new NDR arrives (and with the reminder).
    # simulated = record and show the message, don't deliver it (no SMS/WhatsApp provider configured)
    # off       = don't send; ops uses the one-click button
    notify_provider: str = field(default_factory=lambda: os.getenv("NOTIFY_PROVIDER", "simulated").lower())
    quiet_start_hour: int = field(default_factory=lambda: _int("QUIET_HOURS_START", 21))  # IST, no messages from...
    quiet_end_hour: int = field(default_factory=lambda: _int("QUIET_HOURS_END", 9))  # ...until

    # Conversation behaviour
    reminder_minutes: int = field(default_factory=lambda: _int("REMINDER_MINUTES", 30))
    handoff_minutes_after_reminder: int = field(default_factory=lambda: _int("HANDOFF_MINUTES", 60))

    # Protects /api/cron/* and the ops API (simple shared secret)
    cron_secret: str = field(default_factory=lambda: os.getenv("CRON_SECRET", ""))
    ops_token: str = field(default_factory=lambda: os.getenv("OPS_TOKEN", ""))

    # Cost model (INR) for the metrics page / eval report
    cost_per_message_inr: float = field(default_factory=lambda: float(os.getenv("COST_PER_MESSAGE_INR", "0.35")))
    llm_cost_per_1k_tokens_inr: float = field(default_factory=lambda: float(os.getenv("LLM_COST_PER_1K_TOKENS_INR", "0.0")))

    @property
    def llm_active(self) -> bool:
        return self.llm_enabled and bool(self.groq_api_key)


settings = Settings()
