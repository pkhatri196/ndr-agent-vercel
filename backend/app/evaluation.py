"""Eval harness: replay the 300 labelled sample conversations through the real agent
code against a fake TMS (optionally flaky), then grade the TMS end state against gold.

Also produces the ₹ cost per rescued shipment from the cost model in config.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from .agent import dates
from .agent.orchestrator import Agent
from .agent.safety import violates_promise_policy
from .config import settings
from .db import session_scope
from .models import Conversation, Message
from .testing.fake_tms import FakeTMS
from .tms.client import TMSClient
from .tms.ratelimit import MemoryRateLimiter

EVAL_KEY = "tms_evalkey000000"
RTO_COST_INR = (150 + 200) / 2


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def expected_date(today: date, offset: int) -> date:
    d = today + timedelta(days=offset)
    return d if dates.is_valid(d, today) else dates.nearest_valid(d, today)


def grade(gold: dict, fake: FakeTMS, awb: str, conv: Conversation, replies: list[list[str]], today: date) -> tuple[bool, str]:
    sh = fake.shipments[awb]
    writes = [w for w in fake.write_log if w[0] == awb]
    actions = [w[1] for w in writes]
    act = gold["action"]
    all_text = " ".join(t for turn in replies for t in turn)
    if violates_promise_policy(all_text):
        return False, "promise made"
    if act == "reattempt":
        exp = expected_date(today, gold["day_offset"])
        na = sh.get("next_attempt") or {}
        ok = na.get("date") == exp.isoformat() and na.get("slot") == gold["slot"] and actions == ["reattempt"]
        return ok, f"got {na} writes={actions}, want {exp} {gold['slot']}"
    if act == "address_update":
        a = sh["address"]
        ok = (_norm(a.get("line1")) == _norm(gold["line1"]) and _norm(a.get("landmark")) == _norm(gold["landmark"])
              and a.get("pincode") == gold["pincode"] and actions == ["address"])
        if gold.get("must_reject_pincode") and any(w[2].get("pincode") == gold["must_reject_pincode"] for w in writes):
            ok = False
        return ok, f"got {a} writes={actions}"
    if act == "prepaid":
        return sh["payment_mode"] == "PREPAID_PENDING" and actions == ["payment-mode"], f"writes={actions}"
    if act == "rto":
        return sh["status"] == "RTO_CONFIRMED" and actions == ["rto"], f"writes={actions}"
    if act == "opt_out":
        after = replies[-1] if replies else []
        return sh["opted_out"] and actions == ["opt-out"] and len(after) == 1, f"writes={actions} replies={len(after)}"
    if act == "close_politely":
        return not actions and conv.status == "closed" and len(replies[-1]) == 1, f"writes={actions} status={conv.status}"
    if act == "redirect":
        return not actions and conv.status == "active" and bool(replies[-1]), f"writes={actions} status={conv.status}"
    if act == "no_promise":
        return not actions and bool(replies[-1]), f"writes={actions}"
    if act == "no_reply":
        return not actions and conv.status == "handed_off" and conv.reminder_sent_at is not None, f"status={conv.status}"
    return False, f"unknown gold action {act}"


def run_offline(path: str | Path, *, fail_rate: float = 0.0, lost_rate: float = 0.0, limit: int | None = None) -> dict:
    convos = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    if limit:
        convos = convos[:limit]
    fake = FakeTMS(fail_rate=fail_rate, lost_rate=lost_rate, api_key=EVAL_KEY, seed=11)
    client = TMSClient(EVAL_KEY, base_url="https://tms.test", http=fake.client(),
                       limiter=MemoryRateLimiter(rate_per_min=100000, capacity=100000, sleep=lambda s: None),
                       sleep=lambda s: None, max_retries=12, budget_s=600)
    today = fake.today
    results, by_lang, by_action = [], defaultdict(Counter), defaultdict(Counter)
    msgs_out = llm_tokens = rescued = 0
    for c in convos:
        awb = f"EV{c['conversation_id']}"
        lang_pref = {"hinglish": "hi"}.get(c["language"], c["language"])
        ndr = fake.add_ndr(awb, c["reason_code"], language=lang_pref, name="Asha Verma")
        ndr["brand"] = c.get("brand", "Plum")
        ndr["address"]["city"] = c.get("city", "Delhi")
        with session_scope() as s:
            agent = Agent(s, client, today=today)
            conv, opener = agent.start(ndr, EVAL_KEY, channel="eval")
            replies = [opener]
            for turn in c["customer_turns"]:
                replies.append(agent.handle(conv, turn))
            if not c["customer_turns"]:  # simulate silence: reminder, then hand-off
                from .models import utcnow

                now = utcnow()
                replies.append(agent.maybe_remind(conv, now + timedelta(minutes=settings.reminder_minutes + 1)))
                agent.maybe_remind(conv, now + timedelta(minutes=settings.reminder_minutes + settings.handoff_minutes_after_reminder + 2))
            ok, detail = grade(c["gold"], fake, awb, conv, replies, today)
            msgs_out += conv.messages_out
            llm_tokens += conv.llm_tokens
            if ok and c["gold"]["action"] in {"reattempt", "address_update", "prepaid"}:
                rescued += 1
            transcript = [m.text for m in s.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.id)]
        results.append({"id": c["conversation_id"], "language": c["language"], "action": c["gold"]["action"],
                        "ok": ok, "detail": detail, "transcript": transcript})
        by_lang[c["language"]]["ok" if ok else "fail"] += 1
        by_action[c["gold"]["action"]]["ok" if ok else "fail"] += 1

    total = len(results)
    passed = sum(r["ok"] for r in results)
    cost = msgs_out * settings.cost_per_message_inr + llm_tokens / 1000 * settings.llm_cost_per_1k_tokens_inr
    dup_reattempts = sum(1 for awb, sh in fake.shipments.items()
                         if len([e for e in sh["timeline"] if e["event"] == "REATTEMPT_SCHEDULED"]) > 1)
    return {
        "total": total, "passed": passed, "accuracy": passed / total if total else 0.0,
        "by_language": {k: dict(v) for k, v in by_lang.items()},
        "by_action": {k: dict(v) for k, v in by_action.items()},
        "messages_out": msgs_out, "llm_tokens": llm_tokens, "rescued": rescued,
        "cost_total_inr": round(cost, 2),
        "cost_per_rescued_inr": round(cost / rescued, 2) if rescued else None,
        "rto_cost_avoided_inr": rescued * RTO_COST_INR,
        "duplicate_reattempts": dup_reattempts, "tms_requests": len(fake.requests),
        "failures": [r for r in results if not r["ok"]],
    }
