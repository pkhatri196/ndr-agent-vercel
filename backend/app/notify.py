"""Automatic delivery of the chat link to the customer's phone.

When the poller (or the TMS webhook) opens a conversation for a new NDR, the customer gets one
short message with the link to their chat; if they stay silent, the reminder goes the same way.
Rules: never to an opted-out customer, at most one link and one reminder per conversation,
nothing during quiet hours (21:00-09:00 IST; queued until morning), failed sends retried by the tick.

The provider is a setting. No SMS/WhatsApp provider is configured in the demo, so the default
"simulated" provider records exactly what would be sent and shows it in the console; a real
provider (an Indian SMS gateway, Meta WhatsApp Cloud API) only needs a `_send_<name>` function.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .agent.orchestrator import phone_hash
from .agent.templates import render
from .config import settings
from .models import KV, Conversation, Notification, OptOut, Shipment, utcnow
from .timeline import add_event
from .util import IST, as_utc, get_logger, normalize_phone

log = get_logger("notify")
MAX_ATTEMPTS = 5


def public_base_url() -> str:
    if settings.public_base_url:
        return settings.public_base_url
    vercel = os.getenv("VERCEL_PROJECT_PRODUCTION_URL") or os.getenv("VERCEL_URL")
    return f"https://{vercel}" if vercel else "http://localhost:8000"


def chat_link(conv: Conversation, base: str | None = None) -> str:
    return f"{(base or public_base_url()).rstrip('/')}/chat/{conv.id}"


def in_quiet_hours(now: datetime) -> bool:
    h = as_utc(now).astimezone(IST).hour
    start, end = settings.quiet_start_hour, settings.quiet_end_hour
    return (h >= start or h < end) if start > end else (start <= h < end)


def next_allowed(now: datetime) -> datetime:
    """Now, or 09:00 IST the next morning if we're inside quiet hours."""
    if not in_quiet_hours(now):
        return as_utc(now)
    local = as_utc(now).astimezone(IST)
    morning = local.replace(hour=settings.quiet_end_hour, minute=0, second=0, microsecond=0)
    if local.hour >= settings.quiet_end_hour:
        morning += timedelta(days=1)
    return morning.astimezone(timezone.utc)  # stored in UTC: SQLite drops the timezone


def _mask(phone: str) -> str:
    return ("••••••" + phone[-4:]) if phone else ""


def queue(s: Session, conv: Conversation, kind: str, now: datetime | None = None) -> Notification | None:
    """Queue (and, outside quiet hours, send right away) one message of `kind` for this conversation."""
    if settings.notify_provider == "off":
        return None
    if s.execute(select(Notification).where(Notification.conversation_id == conv.id, Notification.kind == kind)).first():
        return None  # at most one link and one reminder per conversation
    sh = s.get(Shipment, conv.ndr_id)
    phone = normalize_phone(sh.customer_phone if sh else "") or ""
    first = ((sh.customer_name if sh else "") or "").split(" ")[0]
    key = "chat_link" if kind == "chat_link" else "reminder_link"
    text = render(key, conv.language, name=first, brand=conv.brand or "", awb=conv.awb, link=chat_link(conv))
    now = now or utcnow()
    n = Notification(conversation_id=conv.id, awb=conv.awb, kind=kind, provider=settings.notify_provider,
                     to_masked=_mask(phone), phone_hash=phone_hash(phone) if phone else "", text=text,
                     scheduled_for=next_allowed(now))
    s.add(n)
    s.flush()
    if as_utc(n.scheduled_for) > as_utc(now):
        add_event(s, conv.awb, f"{kind}_scheduled", conv.id, reason="quiet hours",
                  at=n.scheduled_for.astimezone(IST).strftime("%d %b %H:%M IST"))
    else:
        _deliver(s, n, conv, now)
    return n


def send_due(s: Session, now: datetime | None = None, limit: int = 50) -> int:
    """Send queued messages whose time has come (after quiet hours) and retry failed ones."""
    now = now or utcnow()
    if in_quiet_hours(now):
        return 0
    rows = s.execute(select(Notification).where(Notification.status.in_(["scheduled", "failed"]),
                                                Notification.attempts < MAX_ATTEMPTS)
                     .order_by(Notification.id).limit(limit)).scalars().all()
    sent = 0
    for n in rows:
        if as_utc(n.scheduled_for) > now:
            continue
        conv = s.get(Conversation, n.conversation_id)
        if conv is not None and _deliver(s, n, conv, now):
            sent += 1
    return sent


def _blocked(s: Session, conv: Conversation, n: Notification) -> str | None:
    if conv.status == "opted_out":
        return "customer opted out"
    if n.phone_hash and s.execute(select(OptOut).where(OptOut.phone_hash == n.phone_hash)).first():
        return "number opted out"
    if conv.state == "closed":
        return "conversation already closed"
    if n.kind == "reminder" and conv.status != "active":
        return "conversation no longer waiting"
    if not n.phone_hash:
        return "no phone number on the NDR"
    return None


def _deliver(s: Session, n: Notification, conv: Conversation, now: datetime) -> bool:
    reason = _blocked(s, conv, n)
    if reason:
        n.status, n.error = "skipped", reason
        add_event(s, conv.awb, f"{n.kind}_skipped", conv.id, reason=reason)
        return False
    n.attempts += 1
    try:
        ref = PROVIDERS[n.provider](n, s)
    except Exception as e:  # provider down: keep it queued for the next tick
        n.status, n.error = "failed", str(e)[:200]
        add_event(s, conv.awb, f"{n.kind}_send_failed", conv.id, provider=n.provider, error=n.error)
        log.warning("notification %s failed: %s", n.id, n.error)
        return False
    n.status, n.sent_at, n.error = "sent", now, ""
    add_event(s, conv.awb, f"{n.kind}_sent", conv.id, via=n.provider, to=n.to_masked, ref=ref)
    if n.kind == "chat_link" and s.get(KV, f"chat_link_shared:{conv.id}") is None:
        s.add(KV(key=f"chat_link_shared:{conv.id}", value={"at": now.isoformat(), "via": f"auto:{n.provider}"}))
    return True


def _send_simulated(n: Notification, s: Session) -> str:
    """No provider configured: the message is recorded (and shown in the console) but not delivered."""
    log.info("simulated send of %s to %s", n.kind, n.to_masked)
    return f"sim-{n.id}"


PROVIDERS = {"simulated": _send_simulated}
