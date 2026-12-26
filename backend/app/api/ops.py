"""Ops console API: live list, conversation + timeline, human takeover, metrics."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..agent.orchestrator import is_number_opted_out, ops_release, ops_send, ops_takeover
from ..util import normalize_phone
from ..timeline import add_event
from ..agent.safety import mask_pii
from ..config import settings
from ..db import get_session
from ..models import KV, Conversation, Event, Message, Notification, Outbox, Shipment, utcnow
from fastapi.responses import JSONResponse

from ..services import api_key_for, metrics, poll_ndrs, poll_status, run_due_reminders, start_for_ndr, tick
from ..tms.client import TMSError, client_for

router = APIRouter(prefix="/api/ops", tags=["ops"])


def _auth(x_ops_token: str | None = Header(default=None), token: str | None = Query(default=None)) -> None:
    if settings.ops_token and settings.ops_token not in {x_ops_token, token}:
        raise HTTPException(401, "Ops token required")


class OpsMessage(BaseModel):
    text: str
    agent: str = "ops"


def _mask_phone(phone: str) -> str:
    return ("•" * 6 + phone[-4:]) if phone else ""


def _row(s: Session, c: Conversation, sh: Shipment | None) -> dict:
    last = s.execute(select(Message).where(Message.conversation_id == c.id).order_by(Message.id.desc())).scalars().first()
    return {
        "id": c.id, "awb": c.awb, "brand": c.brand, "reason_code": c.reason_code, "language": c.language,
        "status": c.status, "channel": c.channel, "needs_human": c.needs_human, "human_mode": c.human_mode,
        "outcome": c.outcome, "flags": c.flags, "customer": (sh.customer_name if sh else ""),
        "phone": _mask_phone(sh.customer_phone if sh else ""), "city": ((sh.address or {}).get("city") if sh else ""),
        "created_at": c.created_at.isoformat(), "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None,
        "reminder_sent": c.reminder_sent_at is not None,
        "link": ("opened" if s.get(KV, f"chat_opened:{c.id}") else "sent" if s.get(KV, f"chat_link_shared:{c.id}") else None),
        "last_message": ({"role": last.role, "text": last.text[:140], "at": last.created_at.isoformat()} if last else None),
    }


@router.get("/conversations", dependencies=[Depends(_auth)])
def list_conversations(status: str | None = None, reason: str | None = None, language: str | None = None,
                       brand: str | None = None, needs_human: bool | None = None, q: str | None = None,
                       limit: int = 200, s: Session = Depends(get_session)) -> dict:
    run_due_reminders(s)  # no cron on the free tier? the console keeps reminders flowing
    stmt = select(Conversation, Shipment).join(Shipment, Shipment.ndr_id == Conversation.ndr_id)
    if status:
        stmt = stmt.where(Conversation.status == status)
    if reason:
        stmt = stmt.where(Conversation.reason_code == reason)
    if language:
        stmt = stmt.where(Conversation.language == language)
    if brand:
        stmt = stmt.where(Conversation.brand == brand)
    if needs_human is not None:
        stmt = stmt.where(Conversation.needs_human.is_(needs_human))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Conversation.awb.ilike(like), Shipment.customer_name.ilike(like), Conversation.brand.ilike(like)))
    rows = s.execute(stmt.order_by(Conversation.created_at.desc()).limit(min(limit, 500))).all()
    brands = sorted({b for (b,) in s.execute(select(Conversation.brand).distinct()) if b})
    return {"items": [_row(s, c, sh) for c, sh in rows], "brands": brands}


def _share(s: Session, request: Request, c: Conversation, sh: Shipment | None) -> dict:
    """The chat link + ready-to-send message for ops to send by WhatsApp / SMS (click-to-chat, no provider)."""
    from ..agent.templates import render

    base = settings.public_base_url or str(request.base_url).rstrip("/")
    link = f"{base}/chat/{c.id}"
    name = ((sh.customer_name if sh else "") or "").split(" ")[0]
    text = render("chat_link", c.language, name=name, brand=c.brand or "", awb=c.awb, link=link)
    phone = normalize_phone(sh.customer_phone if sh else "") or ""
    shared = s.get(KV, f"chat_link_shared:{c.id}")
    opened = s.get(KV, f"chat_opened:{c.id}")
    notes = s.execute(select(Notification).where(Notification.conversation_id == c.id).order_by(Notification.id)).scalars().all()
    return {"link": link, "text": text, "phone": phone.lstrip("+"),
            "allowed": c.status != "opted_out" and c.state != "closed",
            "shared_at": shared.value.get("at") if shared else None,
            "shared_via": shared.value.get("via") if shared else None,
            "opened_at": opened.value.get("at") if opened else None,
            "auto": [{"kind": n.kind, "status": n.status, "provider": n.provider, "to": n.to_masked, "text": n.text,
                      "sent_at": n.sent_at.isoformat() if n.sent_at else None,
                      "scheduled_for": n.scheduled_for.isoformat() if n.scheduled_for else None, "error": n.error}
                     for n in notes]}


@router.get("/conversations/{conversation_id}", dependencies=[Depends(_auth)])
def get_conversation(conversation_id: str, request: Request, tms: bool = False, s: Session = Depends(get_session)) -> dict:
    c = s.get(Conversation, conversation_id)
    if c is None:
        raise HTTPException(404, "Unknown conversation")
    sh = s.get(Shipment, c.ndr_id)
    msgs = s.execute(select(Message).where(Message.conversation_id == c.id).order_by(Message.id)).scalars().all()
    events = s.execute(select(Event).where(Event.awb == c.awb).order_by(Event.id)).scalars().all()
    writes = s.execute(select(Outbox).where(Outbox.awb == c.awb).order_by(Outbox.id)).scalars().all()
    out = {
        "conversation": _row(s, c, sh),
        "share": _share(s, request, c, sh),
        "slots": c.slots, "pending": c.pending,
        "shipment": {"awb": sh.awb, "brand": sh.brand, "reason_code": sh.reason_code, "courier_remark": sh.courier_remark,
                     "attempt_no": sh.attempt_no, "attempted_at": sh.attempted_at, "cod_amount": sh.cod_amount,
                     "payment_mode": sh.payment_mode, "city": (sh.address or {}).get("city"),
                     "pincode": (sh.address or {}).get("pincode"), "items": sh.items} if sh else None,
        "messages": [{"id": m.id, "role": m.role, "text": m.text, "at": m.created_at.isoformat()} for m in msgs],
        "timeline": [{"id": e.id, "type": e.type, "detail": e.detail, "at": e.created_at.isoformat(),
                      "conversation_id": e.conversation_id} for e in events],
        "tms_writes": [{"action": w.action, "status": w.status, "attempts": w.attempts, "idempotency_key": w.idem_key,
                        "payload": w.payload, "error": mask_pii(w.last_error)} for w in writes],
    }
    if tms:
        try:
            out["tms_shipment"] = client_for(api_key_for(s, c)).get_shipment(c.awb)
        except (TMSError, LookupError) as e:
            out["tms_shipment_error"] = str(e)
    return out


@router.post("/conversations/{conversation_id}/takeover", dependencies=[Depends(_auth)])
def takeover(conversation_id: str, agent: str = "ops", s: Session = Depends(get_session)) -> dict:
    c = s.get(Conversation, conversation_id) or _404()
    ops_takeover(s, c, agent)
    return {"ok": True, "human_mode": True}


@router.post("/conversations/{conversation_id}/release", dependencies=[Depends(_auth)])
def release(conversation_id: str, agent: str = "ops", s: Session = Depends(get_session)) -> dict:
    c = s.get(Conversation, conversation_id) or _404()
    ops_release(s, c, agent)
    return {"ok": True, "human_mode": False}


@router.post("/conversations/{conversation_id}/messages", dependencies=[Depends(_auth)])
def send(conversation_id: str, body: OpsMessage, s: Session = Depends(get_session)) -> dict:
    c = s.get(Conversation, conversation_id) or _404()
    if not c.human_mode:
        ops_takeover(s, c, body.agent)  # typing a reply takes the conversation over
    try:
        m = ops_send(s, c, body.text.strip(), body.agent)
    except PermissionError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"ok": True, "id": m.id}


class ShareLog(BaseModel):
    via: str = "whatsapp"  # whatsapp | sms | copy
    to: str | None = None
    agent: str = "ops"


@router.post("/conversations/{conversation_id}/share", dependencies=[Depends(_auth)])
def log_share(conversation_id: str, body: ShareLog, s: Session = Depends(get_session)) -> dict:
    """Ops sent the chat link from their own WhatsApp/SMS: record it on the timeline (the console opens the app)."""
    c = s.get(Conversation, conversation_id) or _404()
    if c.status == "opted_out":
        raise HTTPException(409, "This customer opted out: they must not be messaged")
    number = normalize_phone(body.to) if body.to else None
    if number and is_number_opted_out(s, number):
        raise HTTPException(409, "This number opted out: it must not be messaged")
    via = body.via if body.via in {"whatsapp", "sms", "copy"} else "other"
    add_event(s, c.awb, "chat_link_shared", c.id, via=via, by=body.agent,
              to=_mask_phone(number or "") or "customer's phone")
    row = s.get(KV, f"chat_link_shared:{c.id}")
    if row is None:
        s.add(KV(key=f"chat_link_shared:{c.id}", value={"at": utcnow().isoformat(), "via": via}))
    return {"ok": True}


@router.post("/conversations/{conversation_id}/resolve", dependencies=[Depends(_auth)])
def mark_handled(conversation_id: str, s: Session = Depends(get_session)) -> dict:
    c = s.get(Conversation, conversation_id) or _404()
    c.needs_human = False
    return {"ok": True}


@router.get("/metrics", dependencies=[Depends(_auth)])
def get_metrics(s: Session = Depends(get_session)) -> dict:
    return metrics(s)


@router.post("/sync", dependencies=[Depends(_auth)])
def sync(pages: int = 1, max_new: int = 5, s: Session = Depends(get_session)) -> dict:
    if not settings.tms_api_key:
        raise HTTPException(400, "TMS_API_KEY is not configured")
    try:
        return poll_ndrs(s, settings.tms_api_key, pages=min(pages, 5), max_new=min(max_new, 50), source="manual")
    except TMSError as e:
        # return (not raise) so the session commits and the failed poll is recorded for the console
        return JSONResponse(status_code=503, content={"detail": f"TMS unavailable: {e}"})


class SimulateNdr(BaseModel):
    reason_code: str | None = None
    language: str | None = None
    customer_name: str | None = None


@router.post("/simulate-ndr", dependencies=[Depends(_auth)])
def simulate_ndr(body: SimulateNdr, s: Session = Depends(get_session)):
    """Demo helper: create a new NDR in the TMS sandbox and process it exactly like a polled one
    (conversation opened + chat link sent automatically). Saves waiting for the poller."""
    import random

    if not settings.tms_api_key:
        raise HTTPException(400, "TMS_API_KEY is not configured")
    reasons = ["CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "COD_NOT_READY", "CUSTOMER_REFUSED", "FUTURE_DELIVERY_REQUESTED"]
    names = ["Asha Verma", "Rohit Kumar", "Priya Iyer", "Imran Shaikh", "Kavya Nair", "Arjun Mehta"]
    lang = body.language or random.choice(["en", "hi", "ta", "en"])
    client = client_for(settings.tms_api_key)
    try:
        ndr = client.request("POST", "/v1/sandbox/ndr", json={"reason_code": body.reason_code or random.choice(reasons),
                                                             "language": lang, "customer_name": body.customer_name or random.choice(names)})
    except TMSError as e:
        return JSONResponse(status_code=503, content={"detail": f"TMS unavailable: {e}"})
    conv, _ = start_for_ndr(s, client, ndr, settings.tms_api_key, channel="web")
    add_event(s, conv.awb, "simulated_ndr", conv.id)
    return {"conversation_id": conv.id, "awb": conv.awb}


@router.get("/status", dependencies=[Depends(_auth)])
def status(s: Session = Depends(get_session)) -> dict:
    return poll_status(s)


@router.post("/tick", dependencies=[Depends(_auth)])
def manual_tick(s: Session = Depends(get_session)) -> dict:
    return tick(s, source="manual")


def _404():
    raise HTTPException(404, "Unknown conversation")
