"""Test hooks used by the automated graders. Contract kept EXACTLY as specified.

Enabled only when EVAL_HOOKS_ENABLED=1.
  POST /api/eval/conversations            {"awb", "tms_api_key"} -> {"conversation_id", "messages": [{"text"}]}
  POST /api/eval/conversations/{id}/messages  {"text"}           -> {"messages": [{"text"}]}
The second call returns only after any TMS write-back has finished (or been safely deferred).
"""
from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..agent.orchestrator import Agent
from ..config import settings
from ..db import get_session
from ..models import Conversation
from ..services import api_key_for
from ..tms.client import TMSError, TMSRejected, client_for

router = APIRouter(prefix="/api/eval", tags=["eval"])

_conv_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(conv_id: str) -> threading.Lock:
    with _locks_guard:
        return _conv_locks.setdefault(conv_id, threading.Lock())


def _enabled() -> None:
    if not settings.eval_hooks_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


class StartIn(BaseModel):
    awb: str
    tms_api_key: str


class MessageIn(BaseModel):
    text: str


@router.post("/conversations", dependencies=[Depends(_enabled)])
def start(body: StartIn, s: Session = Depends(get_session)) -> dict:
    client = client_for(body.tms_api_key)
    try:
        ndr = client.get_ndr_by_awb(body.awb)
    except TMSRejected as e:
        raise HTTPException(status_code=400, detail=f"TMS rejected: {e.code or e}")
    except TMSError as e:
        raise HTTPException(status_code=503, detail=f"TMS unavailable: {e}")
    if not ndr:
        raise HTTPException(status_code=404, detail="No NDR for this AWB")
    conv, texts = Agent(s, client).start(ndr, body.tms_api_key, channel="eval")
    s.commit()
    return {"conversation_id": conv.id, "messages": [{"text": t} for t in texts]}


@router.post("/conversations/{conversation_id}/messages", dependencies=[Depends(_enabled)])
def message(conversation_id: str, body: MessageIn, s: Session = Depends(get_session)) -> dict:
    with _lock_for(conversation_id):  # one turn at a time per conversation
        conv = s.get(Conversation, conversation_id)
        if conv is None:
            raise HTTPException(status_code=404, detail="Unknown conversation")
        client = client_for(api_key_for(s, conv))
        texts = Agent(s, client).handle(conv, body.text)
        s.commit()
    return {"messages": [{"text": t} for t in texts]}
