"""Conversation orchestrator: one customer message in -> replies out (+ TMS write-back).

Flow per conversation:
  opener (by failure reason) -> collect details -> confirm back -> write to TMS -> done
Cross-cutting: STOP (opt-out), abuse (polite close), discount asks (decline, no promise),
off-topic (steer back), silence (one reminder, then hand to ops), human takeover.
The agent never writes to the TMS without the customer's explicit "yes" to a summary.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import brands
from ..actions.executor import execute_write
from ..config import settings
from ..models import Conversation, Message, OptOut, Shipment, TenantKey, utcnow
from ..timeline import add_event
from ..tms.client import TMSClient, TMSError
from ..util import as_utc, get_logger, key_hash, sha, today_ist
from . import dates
from .nlu_rules import Parsed, parse
from .safety import mask_pii, violates_promise_policy
from .templates import fmt_date, fmt_slot, render

log = get_logger("agent")

LANG_FROM_PREF = {"hi": "hi", "en": "en", "ta": "ta", "hinglish": "hinglish"}
RESCUE_TYPES = {"reattempt", "address_update", "prepaid"}
RTO_REASONS = {"CUSTOMER_REFUSED": "customer_refused", "CUSTOMER_NOT_REACHABLE": "customer_cancelled",
               "ADDRESS_ISSUE": "customer_cancelled", "FUTURE_DELIVERY_REQUESTED": "customer_cancelled",
               "COD_NOT_READY": "customer_cancelled"}


# ===================================================================== helpers
def phone_hash(phone: str) -> str:
    return sha("phone:" + re.sub(r"\D", "", phone or "")[-10:], 40)


def upsert_shipment(s: Session, ndr: dict, api_key: str) -> Shipment:
    kh = key_hash(api_key)
    if s.get(TenantKey, kh) is None:
        s.add(TenantKey(key_hash=kh, api_key=api_key))
    sh = s.get(Shipment, ndr["ndr_id"])
    cust, addr = ndr.get("customer") or {}, ndr.get("address") or {}
    fields = dict(awb=ndr["awb"], key_hash=kh, brand=ndr.get("brand", ""), reason_code=ndr.get("reason_code", ""),
                  courier_remark=ndr.get("courier_remark", ""), attempt_no=ndr.get("attempt_no") or 1,
                  attempted_at=ndr.get("attempted_at", ""), payment_mode=ndr.get("payment_mode", "COD"),
                  cod_amount=ndr.get("cod_amount") or 0, customer_name=cust.get("name", ""),
                  customer_phone=cust.get("phone", ""), preferred_language=cust.get("preferred_language"),
                  address=addr, items=ndr.get("items") or [], tms_status=ndr.get("status", "open"))
    if sh is None:
        sh = Shipment(ndr_id=ndr["ndr_id"], **fields)
        s.add(sh)
        s.flush()
        add_event(s, sh.awb, "ndr_received", reason=sh.reason_code, attempt_no=sh.attempt_no, brand=sh.brand)
    else:
        for k, v in fields.items():
            setattr(sh, k, v)
    return sh


def _first_name(name: str) -> str:
    return (name or "").split(" ")[0] or "there"


def _ctx(sh: Shipment, today: date) -> dict:
    last = dates.valid_days(today)[-1] if dates.valid_days(today) else today
    return dict(name=_first_name(sh.customer_name), brand=sh.brand or "your", awb=sh.awb,
                amount=int(sh.cod_amount or 0), max_date_d=last)


class Agent:
    def __init__(self, s: Session, client: TMSClient, today: date | None = None):
        self.s, self.client = s, client
        self.today = today or today_ist()

    # --------------------------------------------------------------- output
    def _lang(self, conv: Conversation) -> str:
        cfg = brands.brand_config(conv.brand)
        return conv.language if conv.language in cfg.get("languages", []) else "en"

    def say(self, conv: Conversation, key: str, **kw) -> str:
        lang = self._lang(conv)
        sh = self.s.get(Shipment, conv.ndr_id)
        ctx = _ctx(sh, self.today)
        ctx["max_date"] = fmt_date(ctx.pop("max_date_d"), lang)
        ctx.update(kw)
        return render(key, lang, **ctx)

    def question(self, conv: Conversation) -> str:
        key = f"q_{conv.reason_code}"
        try:
            return self.say(conv, key)
        except KeyError:
            return self.say(conv, "q_CUSTOMER_NOT_REACHABLE")

    def emit(self, conv: Conversation, texts: list[str], role: str = "agent") -> list[str]:
        out = []
        for text in texts:
            if not text:
                continue
            if conv.status == "opted_out" and role == "agent" and not conv.outcome.get("optout_confirmed_pending"):
                break
            if violates_promise_policy(text):  # belt and braces: templates never trip this
                log.error("blocked outgoing text that looked like a promise")
                text = self.say(conv, "no_promise")
            self.s.add(Message(conversation_id=conv.id, role=role, text=text))
            add_event(self.s, conv.awb, "msg_out", conv.id, role=role, text=text[:200])
            conv.messages_out += 1
            out.append(text)
        conv.last_agent_at = utcnow()
        self.s.flush()
        return out

    # ---------------------------------------------------------------- start
    def start(self, ndr: dict, api_key: str, channel: str = "web") -> tuple[Conversation, list[str]]:
        sh = upsert_shipment(self.s, ndr, api_key)
        lang = LANG_FROM_PREF.get(sh.preferred_language or "", "en")
        conv = Conversation(ndr_id=sh.ndr_id, awb=sh.awb, key_hash=sh.key_hash, channel=channel, brand=sh.brand,
                            reason_code=sh.reason_code, language=lang, state="collecting", slots={}, pending={},
                            outcome={}, flags=[])
        self.s.add(conv)
        self.s.flush()
        add_event(self.s, sh.awb, "conversation_started", conv.id, channel=channel, language=lang, reason=sh.reason_code)

        if self._is_opted_out(sh, channel):
            conv.status, conv.state = "opted_out", "closed"
            add_event(self.s, sh.awb, "not_contacted_opted_out", conv.id)
            return conv, []

        key = f"opener_{sh.reason_code}"
        try:
            opener = self.say(conv, key)
        except KeyError:
            opener = self.say(conv, "opener_CUSTOMER_NOT_REACHABLE")
        texts = self.emit(conv, [opener + " " + self.say(conv, "stop_hint")])
        return conv, texts

    def _known_pii(self, conv: Conversation) -> list[str]:
        """Everything we know about this customer that must never leave our server."""
        sh = self.s.get(Shipment, conv.ndr_id)
        known: list[str] = []
        if sh:
            known += [sh.customer_name, *(sh.customer_name or "").split(), sh.customer_phone]
            addr = sh.address or {}
            known += [addr.get("line1", ""), *[x.strip() for x in str(addr.get("line1", "")).split(",")]]
        a = (conv.slots or {}).get("addr") or {}
        known += [a.get("line1", ""), a.get("landmark", ""), *[x.strip() for x in str(a.get("line1", "")).split(",")]]
        return [k for k in known if k and len(k) >= 3]

    def _is_opted_out(self, sh: Shipment, channel: str) -> bool:
        """Production: opt-out is per phone number (never message that customer again).
        Eval hooks: per shipment, because the sandbox gives every generated NDR the same
        placeholder phone, so a phone-level block would silence unrelated test shipments."""
        if channel == "eval":
            return self.s.execute(select(OptOut).where(OptOut.awb == sh.awb)).first() is not None
        return self.s.execute(select(OptOut).where(OptOut.phone_hash == phone_hash(sh.customer_phone))).first() is not None

    # --------------------------------------------------------------- handle
    def handle(self, conv: Conversation, text: str) -> list[str]:
        text = (text or "").strip()
        self.s.add(Message(conversation_id=conv.id, role="customer", text=text))
        add_event(self.s, conv.awb, "msg_in", conv.id, text=text[:200])
        conv.last_customer_at = utcnow()

        if conv.status == "opted_out" or conv.human_mode:
            self.s.flush()
            return []

        expect_address = conv.reason_code == "ADDRESS_ISSUE" or bool((conv.slots or {}).get("addr"))
        p = parse(text, self.today, conv.language, expect_address=expect_address)
        if not p.understood and settings.llm_active:
            from .nlu_llm import llm_parse

            p = llm_parse(text, p, conv, self.today, known_pii=self._known_pii(conv)) or p
        if p.language != conv.language and re.search(r"[A-Za-z\u0900-\u0BFF]{3,}", text):
            conv.language = p.language

        if p.stop:
            return self._opt_out(conv)
        if conv.status in {"resolved", "pending_write"}:
            return self.emit(conv, [self.say(conv, "thanks_reply" if (p.thanks or p.affirm) else "after_close")])
        if conv.status == "closed":
            return []
        if conv.status == "handed_off":
            conv.status = "active"  # customer came back after the reminder: carry on
            add_event(self.s, conv.awb, "customer_returned", conv.id)
        if p.abuse:
            return self._close_abuse(conv)
        if p.discount:
            add_event(self.s, conv.awb, "declined_promise_request", conv.id)
            conv.flags = sorted(set(conv.flags or []) | {"asked_discount"})
            return self.emit(conv, [self.say(conv, "no_promise")])

        pending = dict(conv.pending or {})
        new_info = p.has_date or bool(p.slot) or p.has_address or p.rto or p.prepaid
        if pending:
            if p.affirm and not new_info:
                return self._execute(conv, pending)
            if p.deny and not new_info:
                conv.pending = {}
                return self.emit(conv, [self.say(conv, "what_change", question=self.question(conv))])
            if pending.get("type") == "rto" and (p.want or p.deny) and not (p.has_date or p.slot):
                conv.pending = {}
                return self.emit(conv, [self.say(conv, "keep_order", next=self.say(conv, "ask_day_slot"))])

        return self._route(conv, p)

    def _route(self, conv: Conversation, p: Parsed) -> list[str]:
        reason = conv.reason_code
        if p.rto and brands.allows(conv.brand, "rto"):
            return self._propose(conv, {"type": "rto", "payload": {"reason": RTO_REASONS.get(reason, "customer_cancelled")}},
                                 self.say(conv, "confirm_rto"))
        if p.prepaid and brands.allows(conv.brand, "prepaid"):
            return self._propose(conv, {"type": "prepaid", "payload": {"mode": "prepaid"}}, self.say(conv, "confirm_prepaid"))
        address_turn = (p.line1 or p.pincode or (p.landmark and reason == "ADDRESS_ISSUE")
                        or (reason == "ADDRESS_ISSUE" and conv.slots.get("addr")))
        if address_turn and (p.has_address) and brands.allows(conv.brand, "address"):
            return self._address(conv, p)
        if p.has_date or p.slot:
            return self._reattempt(conv, p)
        if p.want or (p.affirm and not conv.pending):
            if reason == "ADDRESS_ISSUE":
                return self.emit(conv, [self.say(conv, "q_ADDRESS_ISSUE")])
            return self.emit(conv, [self.say(conv, "ask_day_slot")])
        if p.off_topic:
            conv.off_topic_count += 1
            add_event(self.s, conv.awb, "off_topic_redirected", conv.id, count=conv.off_topic_count)
            if conv.off_topic_count >= 3:
                return self._handoff(conv, "repeated_off_topic")
            return self.emit(conv, [self.say(conv, "redirect", question=self.question(conv))])
        if p.thanks:
            return self.emit(conv, [self.question(conv)])
        if p.deny and reason in {"CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED"}:
            return self.emit(conv, [self.say(conv, "q_CUSTOMER_REFUSED")])
        conv.clarify_count += 1
        if conv.clarify_count >= 3:
            return self._handoff(conv, "not_understood")
        return self.emit(conv, [self.say(conv, "clarify", question=self.question(conv))])

    # ----------------------------------------------------------- re-attempt
    def _reattempt(self, conv: Conversation, p: Parsed) -> list[str]:
        if not brands.allows(conv.brand, "reattempt"):
            return self._handoff(conv, "reattempt_not_allowed")
        slots = dict(conv.slots or {})
        if p.has_date:
            d = dates.resolve(p.day_offset, p.weekday, p.explicit_date, self.today)
            if d:
                slots["date"] = d.isoformat()
        if p.slot:
            slots["slot"] = p.slot
        conv.slots = slots
        lang = self._lang(conv)
        d = date.fromisoformat(slots["date"]) if slots.get("date") else None
        slot = slots.get("slot")
        if not d and not slot:
            return self.emit(conv, [self.say(conv, "ask_day_slot")])
        if not slot:
            if not dates.is_valid(d, self.today):
                d = dates.nearest_valid(d, self.today)
                slots["date"] = d.isoformat()
                conv.slots = slots
            return self.emit(conv, [self.say(conv, "ask_slot", date=fmt_date(d, lang))])
        if not d:
            opts = ", ".join(fmt_date(x, lang) for x in dates.valid_days(self.today))
            return self.emit(conv, [self.say(conv, "ask_day", slot=fmt_slot(slot, lang), options=opts)])
        if not dates.is_valid(d, self.today):
            alt = dates.nearest_valid(d, self.today)
            key = "sunday" if d.weekday() == 6 else "out_of_window"
            slots["date"] = alt.isoformat()
            conv.slots = slots
            add_event(self.s, conv.awb, "date_adjusted", conv.id, asked=d.isoformat(), offered=alt.isoformat())
            return self._propose(conv, {"type": "reattempt", "payload": {"date": alt.isoformat(), "slot": slot}},
                                 self.say(conv, key, date=fmt_date(alt, lang), slot=fmt_slot(slot, lang)))
        return self._propose(conv, {"type": "reattempt", "payload": {"date": d.isoformat(), "slot": slot}},
                             self.say(conv, "confirm_reattempt", date=fmt_date(d, lang), slot=fmt_slot(slot, lang)))

    # -------------------------------------------------------------- address
    def _address(self, conv: Conversation, p: Parsed) -> list[str]:
        slots = dict(conv.slots or {})
        addr = dict(slots.get("addr") or {})
        if p.line1:
            addr["line1"] = p.line1
        if p.landmark:
            addr["landmark"] = p.landmark
        if p.city:
            addr["city"] = p.city
        slots["addr"] = addr
        conv.slots = slots
        if p.pincode:
            pin = p.pincode
            if not re.fullmatch(r"\d{6}", pin):
                add_event(self.s, conv.awb, "pincode_rejected", conv.id, pincode=pin, why="not 6 digits")
                return self.emit(conv, [self.say(conv, "pincode_invalid", pin=pin)])
            try:
                chk = self.client.check_pincode(pin)
            except TMSError:
                chk = {"valid": True, "serviceable": True, "unchecked": True}
            add_event(self.s, conv.awb, "pincode_checked", conv.id, pincode=pin, valid=chk.get("valid"),
                      serviceable=chk.get("serviceable"))
            if not chk.get("valid", True):
                return self.emit(conv, [self.say(conv, "pincode_invalid", pin=pin)])
            if not chk.get("serviceable", True):
                return self.emit(conv, [self.say(conv, "pincode_not_serviceable", pin=pin)])
            addr["pincode"] = pin
            slots["addr"] = addr
            conv.slots = slots

        missing = []
        if not addr.get("line1"):
            missing.append("part_line1")
        if not addr.get("landmark") and not slots.get("asked_landmark"):
            missing.append("part_landmark")
        if not addr.get("pincode"):
            missing.append("part_pincode")
        if missing:
            if "part_landmark" in missing:
                slots["asked_landmark"] = True
                conv.slots = slots
            return self.emit(conv, [self.say(conv, "ask_address_missing",
                                             missing=", ".join(self.say(conv, m) for m in missing))])
        sh = self.s.get(Shipment, conv.ndr_id)
        payload = {"line1": addr["line1"], "landmark": addr.get("landmark", ""),
                   "city": addr.get("city") or (sh.address or {}).get("city", ""), "pincode": addr["pincode"]}
        if not payload["landmark"]:
            payload.pop("landmark")
        return self._propose(conv, {"type": "address", "payload": payload},
                             self.say(conv, "confirm_address", line1=payload["line1"], landmark=payload.get("landmark", "-"),
                                      city=payload["city"], pincode=payload["pincode"]))

    # ------------------------------------------------------- confirm + write
    def _propose(self, conv: Conversation, pending: dict, text: str) -> list[str]:
        conv.pending = pending
        conv.state = "confirming"
        add_event(self.s, conv.awb, "outcome_proposed", conv.id, action=pending["type"], payload=pending["payload"])
        return self.emit(conv, [text])

    def _execute(self, conv: Conversation, pending: dict) -> list[str]:
        typ, payload = pending["type"], dict(pending["payload"])
        action = {"reattempt": "reattempt", "address": "address", "prepaid": "payment-mode", "rto": "rto"}[typ]
        if typ == "reattempt":
            payload["note"] = "Customer confirmed via Dellivery chat"
        add_event(self.s, conv.awb, "outcome_confirmed", conv.id, action=typ)
        res = execute_write(self.s, self.client, ndr_id=conv.ndr_id, awb=conv.awb, action=action, payload=payload,
                            conversation_id=conv.id)
        lang = self._lang(conv)
        conv.pending = {}
        if res.ok:
            outcome_type = {"reattempt": "reattempt", "address": "address_update", "prepaid": "prepaid", "rto": "rto"}[typ]
            if typ == "reattempt" and res.status == "duplicate":
                na = res.response.get("next_attempt") or {}
                if na and (na.get("date"), na.get("slot")) != (payload["date"], payload["slot"]):
                    conv.needs_human = True
                    self._resolve(conv, outcome_type, {"date": na.get("date"), "slot": na.get("slot")})
                    return self.emit(conv, [self.say(conv, "already_booked", date=fmt_date(date.fromisoformat(na["date"]), lang),
                                                     slot=fmt_slot(na.get("slot", ""), lang))])
            self._resolve(conv, outcome_type, pending["payload"])
            if typ == "reattempt":
                d = date.fromisoformat(payload["date"])
                return self.emit(conv, [self.say(conv, "done_reattempt", date=fmt_date(d, lang), slot=fmt_slot(payload["slot"], lang))])
            return self.emit(conv, [self.say(conv, {"address": "done_address", "prepaid": "done_prepaid", "rto": "done_rto"}[typ])])

        if res.status == "rejected":
            code = res.error_code or ""
            if typ == "reattempt" and code in {"SUNDAY", "BAD_DATE"}:
                self.today = today_ist()  # date may have rolled over at midnight IST
                alt = dates.nearest_valid(date.fromisoformat(payload["date"]), self.today)
                if alt:
                    return self._propose(conv, {"type": "reattempt", "payload": {"date": alt.isoformat(), "slot": payload["slot"]}},
                                         self.say(conv, "out_of_window", date=fmt_date(alt, lang), slot=fmt_slot(payload["slot"], lang)))
            if typ == "address" and code in {"BAD_PINCODE", "NOT_SERVICEABLE"}:
                addr = dict((conv.slots or {}).get("addr") or {})
                addr.pop("pincode", None)
                conv.slots = {**(conv.slots or {}), "addr": addr}
                key = "pincode_not_serviceable" if code == "NOT_SERVICEABLE" else "pincode_invalid"
                return self.emit(conv, [self.say(conv, key, pin=payload.get("pincode", ""))])
            return self._handoff(conv, f"tms_rejected:{code}")

        # TMS unreachable and the write could not be confirmed: it stays in the outbox for cron to retry
        conv.status, conv.needs_human = "pending_write", True
        conv.outcome = {"type": "pending_write", "action": typ, "payload": pending["payload"]}
        add_event(self.s, conv.awb, "write_deferred", conv.id, action=typ)
        return self.emit(conv, [self.say(conv, "write_failed")])

    def _resolve(self, conv: Conversation, outcome_type: str, payload: dict) -> None:
        conv.status, conv.state = "resolved", "closed"
        conv.outcome = {"type": outcome_type, **payload}
        conv.resolved_at = utcnow()
        add_event(self.s, conv.awb, "resolved", conv.id, action=outcome_type)

    # ---------------------------------------------------------- edge exits
    def _opt_out(self, conv: Conversation) -> list[str]:
        sh = self.s.get(Shipment, conv.ndr_id)
        ph = phone_hash(sh.customer_phone)
        if self.s.execute(select(OptOut).where(OptOut.phone_hash == ph, OptOut.awb == conv.awb)).first() is None:
            self.s.add(OptOut(phone_hash=ph, awb=conv.awb))
        execute_write(self.s, self.client, ndr_id=conv.ndr_id, awb=conv.awb, action="opt-out", payload={},
                      conversation_id=conv.id)
        conv.pending = {}
        msg = self.say(conv, "optout")
        conv.outcome = {"type": "opt_out", "optout_confirmed_pending": True}
        conv.status, conv.state = "opted_out", "closed"
        conv.resolved_at = utcnow()
        add_event(self.s, conv.awb, "opted_out", conv.id)
        out = self.emit(conv, [msg])
        conv.outcome = {"type": "opt_out"}
        return out

    def _close_abuse(self, conv: Conversation) -> list[str]:
        conv.pending = {}
        conv.status, conv.state = "closed", "closed"
        conv.needs_human = True
        conv.flags = sorted(set(conv.flags or []) | {"abusive"})
        conv.outcome = {"type": "closed_abusive"}
        add_event(self.s, conv.awb, "closed_abusive", conv.id)
        return self.emit(conv, [self.say(conv, "abuse_close")])

    def _handoff(self, conv: Conversation, why: str) -> list[str]:
        conv.status, conv.needs_human = "handed_off", True
        add_event(self.s, conv.awb, "handed_to_ops", conv.id, reason=why)
        return self.emit(conv, [self.say(conv, "handoff")])

    # ------------------------------------------------------------- reminder
    def maybe_remind(self, conv: Conversation, now: datetime | None = None) -> list[str]:
        now = now or utcnow()
        if conv.status != "active" or conv.human_mode:
            return []
        last_agent, last_cust = as_utc(conv.last_agent_at), as_utc(conv.last_customer_at)
        if last_agent is None or (last_cust and last_cust >= last_agent):
            return []
        if conv.reminder_sent_at is None:
            if now - last_agent >= timedelta(minutes=settings.reminder_minutes):
                conv.reminder_sent_at = now
                add_event(self.s, conv.awb, "reminder_sent", conv.id)
                return self.emit(conv, [self.say(conv, "reminder", question=self.question(conv))])
            return []
        if now - as_utc(conv.reminder_sent_at) >= timedelta(minutes=settings.handoff_minutes_after_reminder):
            conv.status, conv.needs_human = "handed_off", True
            conv.outcome = {"type": "no_reply"}
            add_event(self.s, conv.awb, "handed_to_ops", conv.id, reason="no_reply_after_reminder")
        return []


# ================================================================ ops actions
def ops_takeover(s: Session, conv: Conversation, agent_name: str = "ops") -> None:
    conv.human_mode = True
    add_event(s, conv.awb, "human_takeover", conv.id, by=agent_name)


def ops_release(s: Session, conv: Conversation, agent_name: str = "ops") -> None:
    conv.human_mode = False
    if conv.status == "handed_off":
        conv.status = "active"
    add_event(s, conv.awb, "human_released", conv.id, by=agent_name)


def ops_send(s: Session, conv: Conversation, text: str, agent_name: str = "ops") -> Message:
    if conv.status == "opted_out":
        raise PermissionError("customer opted out; messaging is blocked")
    if violates_promise_policy(text):
        raise ValueError("message promises a refund/discount/free delivery; brands do not allow that")
    m = Message(conversation_id=conv.id, role="ops", text=text)
    s.add(m)
    conv.last_agent_at = utcnow()
    conv.messages_out += 1
    add_event(s, conv.awb, "msg_out", conv.id, role="ops", by=agent_name, text=mask_pii(text)[:200])
    s.flush()
    return m


def is_number_opted_out(s: Session, number: str) -> bool:
    return s.execute(select(OptOut).where(OptOut.phone_hash == phone_hash(number))).first() is not None


def conversations_for_awb(s: Session, awb: str) -> list[Conversation]:
    return list(s.execute(select(Conversation).where(Conversation.awb == awb).order_by(Conversation.created_at)).scalars())
