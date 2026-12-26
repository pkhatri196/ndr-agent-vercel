"""Automatic chat-link delivery: sent when the poller opens a chat, quiet hours, one per kind, STOP, reminder."""
import dataclasses
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import config, notify
from app.db import SessionLocal
from app.main import app
from app.models import Conversation, Notification
from app.testing.fake_tms import FakeTMS
from app.tms import client as tms_client
from app.tms.client import TMSClient
from app.tms.ratelimit import MemoryRateLimiter

KEY = "tms_testkey123456"
IST = timezone(timedelta(hours=5, minutes=30))
NOON = datetime(2026, 12, 28, 12, 0, tzinfo=IST).astimezone(timezone.utc)
NIGHT = datetime(2026, 12, 28, 23, 30, tzinfo=IST).astimezone(timezone.utc)


@pytest.fixture
def env(monkeypatch):
    f = FakeTMS(seed=2)
    for i in range(3):
        f.add_ndr(f"AWBN{i}", "CUSTOMER_NOT_REACHABLE", language=["en", "hi", "ta"][i])

    def factory(api_key):
        return TMSClient(api_key, base_url="https://tms.test", http=f.client(),
                         limiter=MemoryRateLimiter(rate_per_min=100000, capacity=100000, sleep=lambda s: None),
                         sleep=lambda s: None, max_retries=10, budget_s=600)

    tms_client._clients.clear()
    for mod in ("app.api.eval", "app.api.chat", "app.api.ops", "app.services", "app.api.webhooks"):
        monkeypatch.setattr(f"{mod}.client_for", factory, raising=False)
    # quiet hours off for the request-driven tests (they run at whatever time the suite runs)
    s = dataclasses.replace(config.settings, tms_api_key=KEY, quiet_start_hour=0, quiet_end_hour=0,
                            public_base_url="https://ndr.example.com", reminder_minutes=30)
    for mod in ("app.notify", "app.services", "app.api.ops", "app.agent.orchestrator"):
        monkeypatch.setattr(f"{mod}.settings", s)
    return f


def _notes(cid=None):
    with SessionLocal() as s:
        q = select(Notification)
        if cid:
            q = q.where(Notification.conversation_id == cid)
        return [(n.kind, n.status, n.provider, n.text) for n in s.execute(q.order_by(Notification.id)).scalars()]


def test_poller_sends_chat_link_automatically_and_open_is_tracked(env):
    api = TestClient(app)
    assert api.post("/api/ops/sync?pages=1&max_new=5").json()["started"] == 3
    notes = _notes()
    assert len(notes) == 3 and all(k == "chat_link" and st == "sent" and p == "simulated" for k, st, p, _ in notes)
    assert any("https://ndr.example.com/chat/" in t for *_, t in notes)
    assert any("\u0B80" <= ch <= "\u0BFF" for *_, t in notes for ch in t)  # Tamil customer -> Tamil message

    row = api.get("/api/ops/conversations").json()["items"][0]
    assert row["link"] == "sent"
    d = api.get(f"/api/ops/conversations/{row['id']}").json()
    assert d["share"]["auto"][0]["status"] == "sent" and d["share"]["shared_at"]
    assert "chat_link_sent" in [e["type"] for e in d["timeline"]]

    api.get(f"/api/chat/{row['id']}")  # the customer taps the link
    d = api.get(f"/api/ops/conversations/{row['id']}").json()
    assert d["share"]["opened_at"] and "chat_link_opened" in [e["type"] for e in d["timeline"]]
    m = api.get("/api/ops/metrics").json()
    assert m["links_sent"] == 3 and m["links_opened"] == 1

    api.post("/api/ops/sync?pages=1&max_new=5")  # polling again never re-sends
    assert len(_notes()) == 3


def test_demo_and_eval_chats_get_no_sms(env):
    api = TestClient(app)
    api.post("/api/eval/conversations", json={"awb": "AWBN0", "tms_api_key": KEY})
    assert _notes() == []


def test_quiet_hours_queue_until_morning(env, monkeypatch):
    s_night = dataclasses.replace(notify.settings, quiet_start_hour=21, quiet_end_hour=9)
    monkeypatch.setattr("app.notify.settings", s_night)
    assert notify.in_quiet_hours(NIGHT) and not notify.in_quiet_hours(NOON)
    assert notify.next_allowed(NIGHT).astimezone(IST).hour == 9
    api = TestClient(app)
    cid = api.post("/api/eval/conversations", json={"awb": "AWBN1", "tms_api_key": KEY}).json()["conversation_id"]
    with SessionLocal() as s:
        conv = s.get(Conversation, cid)
        n = notify.queue(s, conv, "chat_link", now=NIGHT)
        assert n.status == "scheduled" and n.scheduled_for.astimezone(IST).hour == 9
        s.commit()
        s.expire_all()  # read back from the DB: 09:00 IST must survive the round trip (SQLite drops tz)
        from app.util import as_utc
        assert as_utc(n.scheduled_for).astimezone(IST).hour == 9
        assert notify.send_due(s, now=NIGHT + timedelta(hours=2)) == 0  # 01:30 IST: still quiet
        morning = NIGHT + timedelta(hours=10)  # 09:30 IST
        assert notify.send_due(s, now=morning) == 1 and n.status == "sent"
        s.commit()


def test_opted_out_customer_gets_nothing(env):
    api = TestClient(app)
    cid = api.post("/api/eval/conversations", json={"awb": "AWBN2", "tms_api_key": KEY}).json()["conversation_id"]
    api.post(f"/api/eval/conversations/{cid}/messages", json={"text": "STOP"})
    with SessionLocal() as s:
        n = notify.queue(s, s.get(Conversation, cid), "chat_link", now=NOON)
        assert n.status == "skipped" and "opted out" in n.error
        s.commit()


def test_failed_send_is_retried_and_reminder_goes_to_phone(env, monkeypatch):
    calls = {"n": 0}

    def flaky(n, s):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("gateway timeout")
        return "ok"

    monkeypatch.setitem(notify.PROVIDERS, "simulated", flaky)
    api = TestClient(app)
    api.post("/api/ops/sync?pages=1&max_new=1")
    assert _notes()[0][1] == "failed"
    with SessionLocal() as s:
        assert notify.send_due(s, now=NOON) == 1  # next tick retries
        s.commit()
    assert _notes()[0][1] == "sent"

    from app.services import run_due_reminders

    with SessionLocal() as s:
        later = datetime.now(timezone.utc) + timedelta(minutes=45)
        assert run_due_reminders(s, now=later) == 1
        s.commit()
    kinds = [(k, st) for k, st, *_ in _notes()]
    assert ("reminder", "sent") in kinds
    with SessionLocal() as s:  # a second reminder pass never sends another one
        run_due_reminders(s, now=later + timedelta(minutes=5))
        s.commit()
    assert [k for k, *_ in _notes()].count("reminder") == 1


def test_provider_off_sends_nothing(env, monkeypatch):
    monkeypatch.setattr("app.notify.settings", dataclasses.replace(notify.settings, notify_provider="off"))
    TestClient(app).post("/api/ops/sync?pages=1&max_new=5")
    assert _notes() == []


def test_simulate_ndr_runs_the_automatic_path(env):
    api = TestClient(app)
    r = api.post("/api/ops/simulate-ndr", json={"language": "hi"})
    assert r.status_code == 200, r.text
    notes = _notes(r.json()["conversation_id"])
    assert notes and notes[0][:3] == ("chat_link", "sent", "simulated")
