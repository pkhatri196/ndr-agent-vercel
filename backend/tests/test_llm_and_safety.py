import json
import logging
from datetime import date
from types import SimpleNamespace

import httpx
import respx

from app.agent import nlu_llm
from app.agent.nlu_rules import parse
from app.agent.safety import is_stop, mask_pii, violates_promise_policy
from app.config import Settings


def test_mask_pii():
    t = mask_pii("Call me on 9876543210, house 14, pincode 560038, I am Ravi Kumar", known=["Ravi Kumar"])
    assert "9876543210" not in t and "560038" not in t and "Ravi Kumar" not in t
    assert "<PHONE>" in t and "<PINCODE>" in t


def test_logs_are_masked(caplog):
    from app.agent.safety import PIIFilter

    rec = logging.LogRecord("x", logging.INFO, __file__, 1, "customer 9876543210 key tms_abcdef123456", None, None)
    PIIFilter().filter(rec)
    assert "9876543210" not in rec.getMessage() and "tms_abcdef123456" not in rec.getMessage()


def test_promise_policy():
    assert violates_promise_policy("We will give you a 10% discount")
    assert violates_promise_policy("आपको रिफंड मिलेगा")
    assert not violates_promise_policy("Sorry, I can't offer any discount or refund.")
    assert not violates_promise_policy("Your delivery is scheduled for tomorrow.")


def test_stop_variants():
    for t in ["STOP", "stop", "Stop messaging me", "please don't message me", "stop bhejna band karo", "मैसेज मत भेजो"]:
        assert is_stop(t), t
    for t in ["stop wasting my time", "bus stop ke paas", "tomorrow evening"]:
        assert not is_stop(t), t


@respx.mock
def test_llm_fallback_masks_pii_and_maps_intent(monkeypatch):
    monkeypatch.setattr(nlu_llm, "settings", Settings(groq_api_key="gsk_test", llm_enabled=True))
    route = respx.post(nlu_llm.GROQ_URL).mock(return_value=httpx.Response(200, json={
        "choices": [{"message": {"content": json.dumps({"intent": "reschedule", "day_offset": 1, "slot": "evening", "language": "en"})}}],
        "usage": {"total_tokens": 150},
    }))
    conv = SimpleNamespace(reason_code="CUSTOMER_NOT_REACHABLE", llm_tokens=0)
    text = "bro whenever u r free tmrw post-5ish, my no 9876543210"
    rules = parse(text, date(2026, 12, 25))
    p = nlu_llm.llm_parse(text, rules, conv, date(2026, 12, 25))
    sent = json.loads(route.calls[0].request.content)["messages"][1]["content"]
    assert "9876543210" not in sent
    assert p.day_offset == 1 and p.slot == "evening" and conv.llm_tokens == 150


@respx.mock
def test_llm_failure_falls_back(monkeypatch):
    monkeypatch.setattr(nlu_llm, "settings", Settings(groq_api_key="gsk_test", llm_enabled=True))
    respx.post(nlu_llm.GROQ_URL).mock(return_value=httpx.Response(429))
    conv = SimpleNamespace(reason_code="CUSTOMER_NOT_REACHABLE", llm_tokens=0)
    assert nlu_llm.llm_parse("???", parse("???", date(2026, 12, 25)), conv, date(2026, 12, 25)) is None


def test_phone_formats_are_masked():
    for t in ["9876543210", "98765 43210", "+91-98765-43210", "9876-543-210", "098765 43210", "+91 98 76 54 32 10", "9876.543.210"]:
        assert "<PHONE>" in mask_pii(f"call me {t}") and not any(c.isdigit() for c in mask_pii(f"call me {t}")), t


def test_names_are_masked():
    assert "Ravi" not in mask_pii("Hi, my name is Ravi Kumar")
    assert "Ravi" not in mask_pii("I am Ravi, call me later")
    assert "रवि" not in mask_pii("मेरा नाम रवि शर्मा है")
    assert mask_pii("I am travelling tomorrow") == "I am travelling tomorrow"  # not a name


@respx.mock
def test_llm_never_sees_known_customer_pii_or_addresses(monkeypatch):
    monkeypatch.setattr(nlu_llm, "settings", Settings(groq_api_key="gsk_test", llm_enabled=True))
    route = respx.post(nlu_llm.GROQ_URL).mock(return_value=httpx.Response(200, json={
        "choices": [{"message": {"content": json.dumps({"intent": "unclear", "language": "en"})}}], "usage": {}}))
    conv = SimpleNamespace(reason_code="CUSTOMER_NOT_REACHABLE", llm_tokens=0)
    text = "Asha here bro, near Govindpuram main market whatever"
    nlu_llm.llm_parse(text, parse(text, date(2026, 12, 25)), conv, date(2026, 12, 25),
                      known_pii=["Asha Verma", "Asha", "Govindpuram"])
    assert route.calls == [] or ("Asha" not in route.calls[0].request.content.decode()
                                 and "Govindpuram" not in route.calls[0].request.content.decode())
    # an address-like message is never sent at all
    route.calls.reset()
    addr = "G-261, Govindpuram, pincode 110016"
    assert nlu_llm.llm_parse(addr, parse(addr, date(2026, 12, 25), expect_address=True), conv, date(2026, 12, 25)) is None
    assert route.calls.call_count == 0
