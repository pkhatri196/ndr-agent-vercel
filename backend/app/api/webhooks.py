"""TMS webhook receiver (ndr.created). A fast path only: the TMS drops webhooks, so polling
remains the source of truth. We never trust the payload: we re-read the NDR from the TMS."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_session
from ..models import Shipment
from ..services import start_for_ndr
from ..timeline import add_event
from ..tms.client import TMSError, client_for

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


def _find_awb(payload) -> str | None:
    if isinstance(payload, dict):
        if isinstance(payload.get("awb"), str):
            return payload["awb"]
        for k in ("data", "ndr", "payload", "event"):
            found = _find_awb(payload.get(k))
            if found:
                return found
    return None


@router.post("/tms")
async def tms_webhook(request: Request, s: Session = Depends(get_session)) -> dict:
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "invalid JSON")
    awb = _find_awb(payload)
    if not awb or not settings.tms_api_key:
        return {"ok": True, "ignored": True}
    client = client_for(settings.tms_api_key)
    try:
        ndr = client.get_ndr_by_awb(awb)
    except TMSError:
        return {"ok": True, "deferred": True}  # poller will pick it up
    if not ndr or s.get(Shipment, ndr["ndr_id"]) is not None:
        return {"ok": True, "duplicate": True}
    conv, _ = start_for_ndr(s, client, ndr, settings.tms_api_key, channel="web")
    add_event(s, awb, "webhook_received", conv.id)
    return {"ok": True, "conversation_id": conv.id}
