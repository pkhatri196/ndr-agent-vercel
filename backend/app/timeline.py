from __future__ import annotations

from sqlalchemy.orm import Session

from .agent.safety import mask_pii
from .models import Event


def add_event(s: Session, awb: str, type_: str, conversation_id: str | None = None, **detail) -> Event:
    """Append to the per-shipment timeline. Free-text values are PII-masked."""
    clean = {k: (mask_pii(v) if isinstance(v, str) and k not in {"action", "status", "code", "slot", "date"} else v)
             for k, v in detail.items()}
    ev = Event(awb=awb, conversation_id=conversation_id, type=type_, detail=clean)
    s.add(ev)
    s.flush()
    return ev
