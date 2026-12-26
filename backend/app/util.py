from __future__ import annotations

import re

import hashlib
import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))


def sha(text: str, n: int = 64) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:n]


def key_hash(api_key: str) -> str:
    return sha("tmskey:" + api_key, 32)


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def today_ist(now: datetime | None = None) -> date:
    now = now or datetime.now(timezone.utc)
    return now.astimezone(IST).date()


def as_utc(dt: datetime | None) -> datetime | None:
    """SQLite drops tzinfo; treat naive datetimes as UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def get_logger(name: str) -> logging.Logger:
    from .agent.safety import install_pii_log_filter

    install_pii_log_filter()
    return logging.getLogger(name)


def normalize_phone(number: str | None) -> str | None:
    """'+91 98765-43210' / '9876543210' / '09876543210' -> '+919876543210'."""
    if not number:
        return None
    raw = number.strip()
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+"):
        return "+" + digits if len(digits) >= 8 else None
    if len(digits) == 10:
        return "+91" + digits
    if len(digits) == 12 and digits.startswith("91"):
        return "+" + digits
    if len(digits) == 11 and digits.startswith("0"):
        return "+91" + digits[1:]
    return "+" + digits if len(digits) >= 8 else None
