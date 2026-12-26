"""Glue used by the HTTP layer: start conversations, poll the TMS, reminders, metrics."""
from __future__ import annotations

import statistics
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .actions.executor import retry_pending
from .agent.orchestrator import Agent
from .config import settings
from . import notify
from .models import KV, Conversation, Message, Notification, Outbox, Shipment, TenantKey, utcnow
from .timeline import add_event
from .tms.client import TMSClient, client_for
from .util import as_utc, get_logger, key_hash

log = get_logger("services")


def api_key_for(s: Session, conv: Conversation) -> str:
    tk = s.get(TenantKey, conv.key_hash)
    if tk is None:
        raise LookupError("unknown TMS key for conversation")
    return tk.api_key


def start_for_ndr(s: Session, client: TMSClient, ndr: dict, api_key: str, channel: str) -> tuple[Conversation, list[str]]:
    """New NDR found by the poller/webhook: open the conversation and send the customer the chat link."""
    conv, texts = Agent(s, client).start(ndr, api_key, channel=channel)
    if texts:  # not opened for opted-out customers
        notify.queue(s, conv, "chat_link")
    return conv, texts


def active_conversation_for_ndr(s: Session, ndr_id: str) -> Conversation | None:
    return s.execute(select(Conversation).where(Conversation.ndr_id == ndr_id)
                     .order_by(Conversation.created_at.desc())).scalars().first()


# ------------------------------------------------------------------ polling
def _set_kv(s: Session, key: str, value: dict) -> None:
    row = s.get(KV, key)
    if row is None:
        s.add(KV(key=key, value=value))
    else:
        row.value = value


def poll_status(s: Session) -> dict:
    """What the console shows: when we last polled the TMS, who triggered it, and how it went."""
    last_poll = (s.get(KV, "last_poll") or KV(value={})).value or None
    last_tick = (s.get(KV, "last_tick") or KV(value={})).value or None
    healthy = False
    if last_tick and last_tick.get("source") != "manual":
        age = (utcnow() - as_utc(datetime.fromisoformat(last_tick["at"]))).total_seconds()
        healthy = age <= 5 * 60
    return {"last_poll": last_poll, "last_tick": last_tick, "scheduler_running": healthy,
            "tms_key_configured": bool(settings.tms_api_key)}


def poll_ndrs(s: Session, api_key: str, pages: int = 2, max_new: int = 10, source: str = "manual") -> dict:
    """Read the next `pages` pages of open NDRs (cursor kept in the DB) and open chats for new ones.

    The webhook drops events (per the TMS team), so polling is the source of truth.
    Pages are walked a few per tick to stay inside 30 req/min.
    """
    client = client_for(api_key)
    kv_key = f"ndr_cursor:{key_hash(api_key)}"
    kv = s.get(KV, kv_key) or KV(key=kv_key, value={"page": 1})
    s.add(kv)
    page = int(kv.value.get("page", 1))
    started, seen = 0, 0
    try:
        for _ in range(pages):
            body = client.request("GET", "/v1/ndr", params={"status": "open", "page": page, "per_page": 50})
            for ndr in body.get("data", []):
                seen += 1
                if started >= max_new:
                    break
                if s.get(Shipment, ndr["ndr_id"]) is None:
                    start_for_ndr(s, client, ndr, api_key, channel="web")
                    started += 1
            page = body.get("next_page") or 1
            if page == 1 or started >= max_new:
                break
    except Exception as e:
        _set_kv(s, "last_poll", {"at": utcnow().isoformat(), "source": source, "ok": False,
                                 "seen": seen, "started": started, "error": str(e)[:200]})
        raise
    kv.value = {"page": page, "at": utcnow().isoformat()}
    _set_kv(s, "last_poll", {"at": utcnow().isoformat(), "source": source, "ok": True,
                             "seen": seen, "started": started, "next_page": page})
    return {"seen": seen, "started": started, "next_page": page}


def run_due_reminders(s: Session, now: datetime | None = None, limit: int = 50) -> int:
    """Reminders need no TMS calls, so this is cheap enough to run on every console poll."""
    rows = s.execute(select(Conversation).where(Conversation.status == "active", Conversation.human_mode.is_(False))
                     .order_by(Conversation.last_agent_at).limit(limit)).scalars().all()
    sent = 0
    for conv in rows:
        try:
            client = client_for(api_key_for(s, conv))
        except LookupError:
            continue
        if Agent(s, client).maybe_remind(conv, now):
            sent += 1
            if s.execute(select(Notification).where(Notification.conversation_id == conv.id,
                                                    Notification.kind == "chat_link")).first():
                notify.queue(s, conv, "reminder", now)  # they may have closed the chat: remind on the phone too
    notify.send_due(s, now)  # queued overnight messages go out after quiet hours; failed ones are retried
    return sent


def tick(s: Session, source: str = "scheduler") -> dict:
    out: dict = {}
    _set_kv(s, "last_tick", {"at": utcnow().isoformat(), "source": source})
    if settings.tms_api_key:
        try:
            out["poll"] = poll_ndrs(s, settings.tms_api_key, pages=1, max_new=int(settings_max_new()), source=source)
        except Exception as e:  # never let a flaky TMS break reminders
            out["poll_error"] = str(e)[:200]
    else:
        out["poll_error"] = "TMS_API_KEY is not configured"
        _set_kv(s, "last_poll", {"at": utcnow().isoformat(), "source": source, "ok": False,
                                 "error": out["poll_error"]})
    out["reminders"] = run_due_reminders(s)
    try:
        out["retried_writes"] = retry_pending(s, client_for)
    except Exception as e:
        out["retry_error"] = str(e)[:200]
    return out


def settings_max_new() -> int:
    import os

    return int(os.getenv("SYNC_MAX_NEW_PER_TICK", "5"))


# ------------------------------------------------------------------ metrics
def metrics(s: Session) -> dict:
    convs = s.execute(select(Conversation)).scalars().all()
    total = len(convs)
    replied_ids = set(s.execute(select(Message.conversation_id).where(Message.role == "customer").distinct()).scalars())
    contacted = sum(1 for c in convs if c.messages_out > 0)
    engaged = sum(1 for c in convs if c.id in replied_ids)
    outcomes = [(c.outcome or {}).get("type") for c in convs]
    rescued = sum(1 for o in outcomes if o in {"reattempt", "address_update", "prepaid"})
    resolve_mins = [((as_utc(c.resolved_at) - as_utc(c.created_at)).total_seconds() / 60)
                    for c in convs if c.resolved_at and c.status == "resolved"]
    msgs = sum(c.messages_out for c in convs)
    tokens = sum(c.llm_tokens for c in convs)
    cost = msgs * settings.cost_per_message_inr + tokens / 1000 * settings.llm_cost_per_1k_tokens_inr
    by_reason: dict[str, dict] = {}
    for c in convs:
        r = by_reason.setdefault(c.reason_code or "UNKNOWN", {"total": 0, "rescued": 0, "rto": 0})
        r["total"] += 1
        t = (c.outcome or {}).get("type")
        r["rescued"] += t in {"reattempt", "address_update", "prepaid"}
        r["rto"] += t == "rto"
    outbox = dict(s.execute(select(Outbox.status, func.count()).group_by(Outbox.status)).all())
    links_sent = s.execute(select(func.count()).select_from(KV).where(KV.key.like("chat_link_shared:%"))).scalar() or 0
    links_opened = s.execute(select(func.count()).select_from(KV).where(KV.key.like("chat_opened:%"))).scalar() or 0
    return {
        "conversations": total,
        "contacted": contacted,
        "replied": engaged,
        "resolved": sum(1 for c in convs if c.status == "resolved"),
        "rescued": rescued,
        "rescued_pct": round(100 * rescued / contacted, 1) if contacted else 0.0,
        "rto_confirmed": outcomes.count("rto"),
        "opted_out": outcomes.count("opt_out"),
        "abusive_closed": outcomes.count("closed_abusive"),
        "needs_human": sum(1 for c in convs if c.needs_human and c.status not in {"resolved", "opted_out"}),
        "human_mode": sum(1 for c in convs if c.human_mode),
        "median_minutes_to_resolve": round(statistics.median(resolve_mins), 1) if resolve_mins else None,
        "messages_out": msgs,
        "cost_total_inr": round(cost, 2),
        "cost_per_rescued_inr": round(cost / rescued, 2) if rescued else None,
        "rto_cost_avoided_inr": rescued * 175,
        "by_reason": by_reason,
        "tms_writes": outbox,
        "links_sent": links_sent,
        "links_opened": links_opened,
        "links_opened_pct": round(100 * links_opened / links_sent, 1) if links_sent else 0.0,
        "notify_provider": settings.notify_provider,
    }


def log_takeover_note(s: Session, conv: Conversation, note: str) -> None:
    add_event(s, conv.awb, "ops_note", conv.id, note=note)
