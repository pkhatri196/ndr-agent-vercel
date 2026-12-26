"""HTTP-level tests of the exact eval-hook contract, ops console API and cron, against the fake TMS."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.testing.fake_tms import FakeTMS
from app.tms import client as tms_client
from app.tms.client import TMSClient
from app.tms.ratelimit import MemoryRateLimiter

KEY = "tms_testkey123456"


@pytest.fixture
def fake(monkeypatch):
    f = FakeTMS(fail_rate=0.2, lost_rate=0.3, seed=5)
    f.add_ndr("AWB9", "CUSTOMER_NOT_REACHABLE", language="hi")

    def factory(api_key):
        return TMSClient(api_key, base_url="https://tms.test", http=f.client(),
                         limiter=MemoryRateLimiter(rate_per_min=100000, capacity=100000, sleep=lambda s: None),
                         sleep=lambda s: None, max_retries=10, budget_s=600)

    tms_client._clients.clear()
    monkeypatch.setattr(tms_client, "client_for", factory)
    for mod in ("app.api.eval", "app.api.chat", "app.api.ops", "app.services", "app.api.webhooks"):
        monkeypatch.setattr(f"{mod}.client_for", factory, raising=False)
    return f


def test_eval_hooks_contract_and_writeback(fake):
    api = TestClient(app)
    r = api.post("/api/eval/conversations", json={"awb": "AWB9", "tms_api_key": KEY})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"conversation_id", "messages"} and body["messages"][0]["text"]
    assert any("\u0900" <= ch <= "\u097F" for ch in body["messages"][0]["text"])  # Hindi preference -> Devanagari
    cid = body["conversation_id"]

    r = api.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Kal shaam ko bhej do"})
    assert r.status_code == 200 and set(r.json()) == {"messages"}
    r = api.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Haan sahi hai"})
    assert r.status_code == 200
    # write-back finished before the response came back
    assert fake.shipments["AWB9"]["status"] == "REATTEMPT_SCHEDULED"
    assert len(fake.events("AWB9", "REATTEMPT_SCHEDULED")) == 1
    # a grader retrying the same message must not double book
    api.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Haan sahi hai"})
    assert len(fake.events("AWB9", "REATTEMPT_SCHEDULED")) == 1

    # ops console sees it
    lst = api.get("/api/ops/conversations").json()["items"]
    assert lst[0]["awb"] == "AWB9" and lst[0]["status"] == "resolved"
    detail = api.get(f"/api/ops/conversations/{cid}").json()
    types = [e["type"] for e in detail["timeline"]]
    assert "tms_write_success" in types or "tms_write_reconciled" in types
    assert "9" * 0 + "•" in detail["conversation"]["phone"]  # phone masked in console
    m = api.get("/api/ops/metrics").json()
    assert m["rescued"] == 1 and m["contacted"] == 1


def test_unknown_awb_404(fake):
    api = TestClient(app)
    assert api.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": KEY}).status_code == 404


def test_eval_hooks_can_be_disabled(fake, monkeypatch):
    from app import config

    monkeypatch.setattr("app.api.eval.settings", config.Settings(eval_hooks_enabled=False))
    api = TestClient(app)
    assert api.post("/api/eval/conversations", json={"awb": "AWB9", "tms_api_key": KEY}).status_code == 404


def test_takeover_flow_over_http(fake):
    api = TestClient(app)
    cid = api.post("/api/eval/conversations", json={"awb": "AWB9", "tms_api_key": KEY}).json()["conversation_id"]
    assert api.post(f"/api/ops/conversations/{cid}/takeover").json()["human_mode"] is True
    assert api.post(f"/api/eval/conversations/{cid}/messages", json={"text": "hello?"}).json() == {"messages": []}
    assert api.post(f"/api/ops/conversations/{cid}/messages", json={"text": "Hi, Priya here. When should we come?"}).status_code == 200
    assert api.post(f"/api/ops/conversations/{cid}/messages", json={"text": "Take 20% discount"}).status_code == 422
    chat = api.get(f"/api/chat/{cid}").json()
    assert chat["messages"][-1]["role"] == "ops"
    api.post(f"/api/ops/conversations/{cid}/release")
    assert api.post(f"/api/chat/{cid}/messages", json={"text": "kal subah"}).json()["messages"]


def test_poll_status_records_source_and_result(fake, monkeypatch):
    from app import config

    monkeypatch.setattr("app.api.ops.settings", config.Settings(tms_api_key=KEY))
    monkeypatch.setattr("app.services.settings", config.Settings(tms_api_key=KEY))
    api = TestClient(app)
    st = api.get("/api/ops/status").json()
    assert st["last_poll"] is None and st["scheduler_running"] is False

    r = api.post("/api/ops/sync?pages=1&max_new=5")
    assert r.status_code == 200, r.text
    st = api.get("/api/ops/status").json()
    assert st["last_poll"]["source"] == "manual" and st["last_poll"]["ok"] is True
    assert st["scheduler_running"] is False  # a button click is not a scheduler

    api.get("/api/cron/tick", headers={"User-Agent": "vercel-cron/1.0"})
    st = api.get("/api/ops/status").json()
    assert st["last_tick"]["source"] == "vercel-cron" and st["scheduler_running"] is True
    assert st["last_poll"]["source"] == "vercel-cron"


def test_chat_link_share_and_open_are_tracked(fake):
    api = TestClient(app)
    cid = api.post("/api/eval/conversations", json={"awb": "AWB9", "tms_api_key": KEY}).json()["conversation_id"]
    share = api.get(f"/api/ops/conversations/{cid}").json()["share"]
    assert share["link"].endswith(f"/chat/{cid}") and share["link"] in share["text"]
    assert any("\u0900" <= ch <= "\u097F" for ch in share["text"])  # Hindi customer -> Devanagari message
    assert share["allowed"] and share["shared_at"] is None

    api.get(f"/api/chat/{cid}")  # opening before any link was sent (e.g. demo) is not counted
    assert api.get(f"/api/ops/conversations/{cid}").json()["share"]["opened_at"] is None

    assert api.post(f"/api/ops/conversations/{cid}/share", json={"via": "whatsapp", "to": "98111 22233"}).status_code == 200
    api.get(f"/api/chat/{cid}")  # the customer taps the link
    api.get(f"/api/chat/{cid}")
    d = api.get(f"/api/ops/conversations/{cid}").json()
    assert d["share"]["shared_at"] and d["share"]["opened_at"]
    types = [e["type"] for e in d["timeline"]]
    assert types.count("chat_link_shared") == 1 and types.count("chat_link_opened") == 1
    assert "98111" not in str(d["timeline"])  # number masked on the timeline

    api.post(f"/api/eval/conversations/{cid}/messages", json={"text": "STOP"})
    assert api.get(f"/api/ops/conversations/{cid}").json()["share"]["allowed"] is False
    assert api.post(f"/api/ops/conversations/{cid}/share", json={"via": "sms"}).status_code == 409
