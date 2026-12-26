"""Customer-facing WhatsApp-style web chat (polling, no websockets: works on Vercel)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agent.orchestrator import Agent
from ..config import settings
from ..db import get_session
from ..models import KV, Conversation, Message, Shipment, utcnow
from ..timeline import add_event
from ..services import api_key_for
from ..tms.client import TMSError, client_for

router = APIRouter(prefix="/api/chat", tags=["chat"])


class MessageIn(BaseModel):
    text: str


class DemoIn(BaseModel):
    reason_code: str = "CUSTOMER_NOT_REACHABLE"
    language: str = "en"
    customer_name: str = "Demo Customer"


class StartIn(BaseModel):
    awb: str


def _view(s: Session, conv: Conversation, after: int = 0) -> dict:
    sh = s.get(Shipment, conv.ndr_id)
    msgs = s.execute(select(Message).where(Message.conversation_id == conv.id, Message.id > after)
                     .order_by(Message.id)).scalars().all()
    return {
        "conversation_id": conv.id, "awb": conv.awb, "brand": conv.brand, "status": conv.status,
        "language": conv.language, "human_mode": conv.human_mode,
        "customer_first_name": (sh.customer_name or "").split(" ")[0] if sh else "",
        "messages": [{"id": m.id, "role": m.role, "text": m.text, "at": m.created_at.isoformat()} for m in msgs],
    }


@router.get("/{conversation_id}")
def get_chat(conversation_id: str, after: int = 0, preview: int = 0, s: Session = Depends(get_session)) -> dict:
    conv = s.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(404, "Unknown conversation")
    if after == 0 and preview == 0:
        _mark_opened(s, conv)
    return _view(s, conv, after)


def _mark_opened(s: Session, conv: Conversation) -> None:
    """First time the customer opens a chat link that ops sent: show it on the timeline (the funnel step)."""
    if s.get(KV, f"chat_link_shared:{conv.id}") is None or s.get(KV, f"chat_opened:{conv.id}") is not None:
        return
    s.add(KV(key=f"chat_opened:{conv.id}", value={"at": utcnow().isoformat()}))
    add_event(s, conv.awb, "chat_link_opened", conv.id)
    s.commit()


@router.post("/{conversation_id}/messages")
def post_message(conversation_id: str, body: MessageIn, s: Session = Depends(get_session)) -> dict:
    conv = s.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(404, "Unknown conversation")
    if not body.text.strip():
        raise HTTPException(400, "Empty message")
    client = client_for(api_key_for(s, conv))
    replies = Agent(s, client).handle(conv, body.text[:1000])
    s.commit()
    return {"messages": [{"text": t} for t in replies], "status": conv.status}


@router.post("/start")
def start_for_awb(body: StartIn, s: Session = Depends(get_session)) -> dict:
    """Open a chat for an existing NDR in our own TMS tenant (TMS_API_KEY)."""
    if not settings.tms_api_key:
        raise HTTPException(400, "TMS_API_KEY is not configured")
    client = client_for(settings.tms_api_key)
    try:
        ndr = client.get_ndr_by_awb(body.awb)
    except TMSError as e:
        raise HTTPException(503, f"TMS unavailable: {e}")
    if not ndr:
        raise HTTPException(404, "No NDR for this AWB")
    conv, _ = Agent(s, client).start(ndr, settings.tms_api_key, channel="web")
    s.commit()
    return _view(s, conv)


@router.post("/demo")
def demo(body: DemoIn, s: Session = Depends(get_session)) -> dict:
    """Create a fresh sandbox NDR and open a chat for it: handy for demos."""
    if not settings.tms_api_key:
        raise HTTPException(400, "TMS_API_KEY is not configured")
    client = client_for(settings.tms_api_key)
    lang = {"hinglish": "hi"}.get(body.language, body.language)
    try:
        ndr = client.request("POST", "/v1/sandbox/ndr", json={"reason_code": body.reason_code, "language": lang,
                                                             "customer_name": body.customer_name})
    except TMSError as e:
        raise HTTPException(503, f"TMS unavailable: {e}")
    conv, _ = Agent(s, client).start(ndr, settings.tms_api_key, channel="web")
    if body.language == "hinglish":
        conv.language = "hinglish"
    s.commit()
    return _view(s, conv)
