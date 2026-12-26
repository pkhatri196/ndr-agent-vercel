"""Per-brand configuration (tone, allowed actions, languages), from brands.yaml."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

ALL_ACTIONS = ["reattempt", "address", "prepaid", "rto"]
DEFAULT = {"tone": "friendly", "allowed_actions": ALL_ACTIONS, "languages": ["en", "hinglish", "hi", "ta"]}


@lru_cache(maxsize=1)
def _load() -> dict:
    path = Path(__file__).with_name("brands.yaml")
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def brand_config(brand: str | None) -> dict:
    data = _load()
    cfg = dict(DEFAULT)
    cfg.update(data.get("default") or {})
    cfg.update((data.get("brands") or {}).get(brand or "", {}) or {})
    return cfg


def allows(brand: str | None, action: str) -> bool:
    return action in brand_config(brand).get("allowed_actions", ALL_ACTIONS)
