"""Idempotent TMS write-back.

Why this exists: the TMS dedupes only on the Idempotency-Key header (probed: a new key
books a *second* re-attempt), and it sometimes loses the response to a write that
succeeded. So for every write we:

  1. derive a deterministic key from (tenant, ndr_id, action, payload)
  2. save it in the `outbox` table and COMMIT before calling the TMS
  3. send it; on 5xx/timeout retry with the SAME key (TMS replays the original result)
  4. if retries run out, read the shipment back and check whether the write landed
  5. guard: once a re-attempt is confirmed for an NDR we never book another one
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Outbox
from ..timeline import add_event
from ..tms.client import TMSClient, TMSRejected, TMSUnavailable
from ..util import canonical, get_logger, sha

log = get_logger("executor")


@dataclass
class WriteResult:
    status: str  # confirmed | rejected | failed | duplicate
    action: str
    response: dict = field(default_factory=dict)
    error_code: str | None = None
    error: str = ""
    reconciled: bool = False

    @property
    def ok(self) -> bool:
        return self.status in {"confirmed", "duplicate"}


def idempotency_key(key_hash: str, ndr_id: str, action: str, payload: dict) -> str:
    return "ndr-" + sha(f"{key_hash}|{ndr_id}|{action}|{canonical(payload)}", 40)


def _matches(action: str, payload: dict, shipment: dict) -> bool:
    """Does the TMS shipment already reflect this write? Used to reconcile lost responses."""
    if action == "reattempt":
        na = shipment.get("next_attempt") or {}
        return na.get("date") == payload.get("date") and na.get("slot") == payload.get("slot")
    if action == "address":
        addr = shipment.get("address") or {}
        return addr.get("pincode") == payload.get("pincode") and addr.get("line1") == payload.get("line1")
    if action == "payment-mode":
        return str(shipment.get("payment_mode", "")).upper().startswith("PREPAID")
    if action == "rto":
        return shipment.get("status") == "RTO_CONFIRMED"
    if action == "opt-out":
        return bool(shipment.get("opted_out"))
    return False


def execute_write(s: Session, client: TMSClient, *, ndr_id: str, awb: str, action: str, payload: dict,
                  conversation_id: str | None = None) -> WriteResult:
    # Guard against double booking: one confirmed re-attempt per NDR, whatever the payload.
    if action == "reattempt":
        prior = s.execute(select(Outbox).where(Outbox.ndr_id == ndr_id, Outbox.action == "reattempt",
                                               Outbox.key_hash == client.key_hash,
                                               Outbox.status == "confirmed")).scalars().first()
        if prior is not None:
            same = prior.payload == payload
            add_event(s, awb, "tms_write_skipped", conversation_id, action=action,
                      reason="identical re-attempt already confirmed" if same else "re-attempt already booked for this NDR")
            return WriteResult("duplicate", action, prior.response)

    key = idempotency_key(client.key_hash, ndr_id, action, payload)
    row = s.execute(select(Outbox).where(Outbox.idem_key == key)).scalar_one_or_none()
    if row is not None and row.status == "confirmed":
        return WriteResult("duplicate", action, row.response)
    if row is None:
        row = Outbox(idem_key=key, key_hash=client.key_hash, conversation_id=conversation_id, ndr_id=ndr_id,
                     awb=awb, action=action, payload=payload, status="pending")
        s.add(row)
    add_event(s, awb, "tms_write_attempt", conversation_id, action=action, payload=payload)
    s.commit()  # persist the key BEFORE the network call

    row.attempts += 1
    try:
        resp = client.write(action, awb, payload, key)
        row.status, row.response, row.last_error = "confirmed", resp, ""
        add_event(s, awb, "tms_write_success", conversation_id, action=action,
                  status=resp.get("status"), next_attempt=resp.get("next_attempt"))
        s.commit()
        return WriteResult("confirmed", action, resp)
    except TMSRejected as e:
        row.status, row.last_error = "rejected", f"{e.code}: {e}"
        add_event(s, awb, "tms_write_rejected", conversation_id, action=action, code=e.code, message=str(e))
        s.commit()
        return WriteResult("rejected", action, {}, e.code, str(e))
    except TMSUnavailable as e:
        row.last_error = str(e)
        add_event(s, awb, "tms_write_unconfirmed", conversation_id, action=action, error=str(e))
        s.commit()
        return _reconcile(s, client, row, conversation_id)


def _reconcile(s: Session, client: TMSClient, row: Outbox, conversation_id: str | None) -> WriteResult:
    try:
        shipment = client.get_shipment(row.awb)
    except Exception as e:  # still down: leave it pending, cron will retry with the same key
        row.status = "pending"
        s.commit()
        log.warning("reconcile failed for %s/%s: %s", row.awb, row.action, e)
        return WriteResult("failed", row.action, {}, None, str(e))
    if _matches(row.action, row.payload, shipment):
        row.status, row.response = "confirmed", {k: shipment.get(k) for k in
                                                ("awb", "status", "next_attempt", "address", "payment_mode", "opted_out")}
        add_event(s, row.awb, "tms_write_reconciled", conversation_id, action=row.action)
        s.commit()
        return WriteResult("confirmed", row.action, row.response, reconciled=True)
    row.status = "pending"
    s.commit()
    return WriteResult("failed", row.action, {}, None, "write not visible in TMS yet")


def retry_pending(s: Session, client_factory, limit: int = 20) -> int:
    """Cron: resend pending writes with their ORIGINAL key (safe: the TMS dedupes on it)."""
    rows = s.execute(select(Outbox).where(Outbox.status == "pending").order_by(Outbox.id).limit(limit)).scalars().all()
    done = 0
    for row in rows:
        from ..models import TenantKey

        tk = s.get(TenantKey, row.key_hash)
        if tk is None:
            continue
        client = client_factory(tk.api_key)
        row.attempts += 1
        try:
            resp = client.write(row.action, row.awb, row.payload, row.idem_key)
            row.status, row.response = "confirmed", resp
            add_event(s, row.awb, "tms_write_success", row.conversation_id, action=row.action, via="retry")
            done += 1
        except TMSRejected as e:
            row.status, row.last_error = "rejected", f"{e.code}: {e}"
            add_event(s, row.awb, "tms_write_rejected", row.conversation_id, action=row.action, code=e.code)
        except TMSUnavailable as e:
            row.last_error = str(e)
            if row.attempts >= 10:
                row.status = "failed"
        s.commit()
    return done
