from datetime import timedelta

import pytest
from conftest import TEST_KEY
from fake_tms import FakeTMS

from app.actions.executor import execute_write, idempotency_key
from app.db import session_scope
from app.tms.client import TMSClient, TMSRejected, TMSUnavailable
from app.tms.ratelimit import MemoryRateLimiter


def make_client(fake: FakeTMS, **kw) -> TMSClient:
    return TMSClient(TEST_KEY, base_url="https://tms.test", http=fake.client(),
                     limiter=MemoryRateLimiter(rate_per_min=6000, capacity=1000, sleep=lambda s: None),
                     sleep=lambda s: None, **kw)


def next_weekday(fake: FakeTMS):
    d = fake.today + timedelta(days=1)
    return d if d.weekday() != 6 else d + timedelta(days=1)


def test_pagination_reads_every_page():
    fake = FakeTMS()
    for i in range(123):
        fake.add_ndr(f"AWB{i:04d}", "CUSTOMER_NOT_REACHABLE")
    c = make_client(fake)
    got = list(c.iter_ndr(status="open", per_page=50))
    assert len(got) == 123
    assert len({n["awb"] for n in got}) == 123
    assert sum(1 for m, p in fake.requests if p == "/v1/ndr") == 3


def test_retries_through_500s():
    fake = FakeTMS(fail_rate=0.5, seed=3)
    for i in range(30):
        fake.add_ndr(f"AWB{i:04d}", "ADDRESS_ISSUE")
    c = make_client(fake, max_retries=20)
    assert len(list(c.iter_ndr(per_page=10))) == 30


def test_429_honours_retry_after_and_does_not_burn_retries():
    fake = FakeTMS(rate_limit=2)
    fake.add_ndr("AWB1", "COD_NOT_READY")
    slept = []
    c = TMSClient(TEST_KEY, base_url="https://tms.test", http=fake.client(),
                  limiter=MemoryRateLimiter(rate_per_min=6000, capacity=1000, sleep=slept.append),
                  sleep=slept.append, max_retries=2)
    for _ in range(6):
        assert c.get_shipment("AWB1")["awb"] == "AWB1"
    assert any(s >= 1 for s in slept)


def test_validation_errors_are_not_retried():
    fake = FakeTMS()
    fake.add_ndr("AWB1", "CUSTOMER_NOT_REACHABLE")
    c = make_client(fake)
    with pytest.raises(TMSRejected) as e:
        c.write("reattempt", "AWB1", {"date": "2020-01-01", "slot": "morning"}, "k1")
    assert e.value.code == "BAD_DATE"
    assert len([r for r in fake.requests if r[0] == "POST"]) == 1


def test_gives_up_with_unavailable_when_tms_is_down():
    fake = FakeTMS(fail_rate=1.0)
    fake.add_ndr("AWB1", "CUSTOMER_NOT_REACHABLE")
    c = make_client(fake, max_retries=3)
    with pytest.raises(TMSUnavailable):
        c.get_shipment("AWB1")


def test_rate_limiter_spaces_requests():
    t = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        t[0] += s

    lim = MemoryRateLimiter(rate_per_min=30, capacity=2, clock=lambda: t[0], sleep=sleep)
    for _ in range(5):
        lim.acquire("k", deadline=1e9)
    # 2 burst tokens, then one every 2 seconds
    assert pytest.approx(sum(slept), rel=0.01) == 6.0


# ----------------------------------------------------------- idempotent writes
@pytest.mark.parametrize("seed", range(15))
def test_lost_responses_never_double_book(seed):
    """TMS applies the write but the response is lost; we must end with exactly ONE re-attempt."""
    fake = FakeTMS(fail_rate=0.3, lost_rate=0.6, seed=seed)
    fake.add_ndr("AWB1", "CUSTOMER_NOT_REACHABLE")
    c = make_client(fake, max_retries=8)
    payload = {"date": next_weekday(fake).isoformat(), "slot": "evening"}
    with session_scope() as s:
        r1 = execute_write(s, c, ndr_id="NDRAWB1", awb="AWB1", action="reattempt", payload=payload)
        # the same outcome is processed again (e.g. caller retried the whole request)
        r2 = execute_write(s, c, ndr_id="NDRAWB1", awb="AWB1", action="reattempt", payload=payload)
    assert r1.ok and r2.ok
    assert len(fake.events("AWB1", "REATTEMPT_SCHEDULED")) == 1


def test_second_different_reattempt_is_blocked():
    fake = FakeTMS()
    fake.add_ndr("AWB1", "CUSTOMER_NOT_REACHABLE")
    c = make_client(fake)
    d = next_weekday(fake).isoformat()
    with session_scope() as s:
        assert execute_write(s, c, ndr_id="NDRAWB1", awb="AWB1", action="reattempt", payload={"date": d, "slot": "morning"}).status == "confirmed"
        assert execute_write(s, c, ndr_id="NDRAWB1", awb="AWB1", action="reattempt", payload={"date": d, "slot": "evening"}).status == "duplicate"
    assert len(fake.events("AWB1", "REATTEMPT_SCHEDULED")) == 1


def test_reconcile_when_retries_exhausted_but_write_landed():
    fake = FakeTMS(lost_rate=1.0, lose_replays=True)  # write applies, every response (and replay) is lost
    fake.add_ndr("AWB1", "COD_NOT_READY")
    c = make_client(fake, max_retries=2)
    with session_scope() as s:
        r = execute_write(s, c, ndr_id="NDRAWB1", awb="AWB1", action="payment-mode", payload={"mode": "prepaid"})
    assert r.status == "confirmed" and r.reconciled
    assert len(fake.events("AWB1", "PAYMENT_LINK_SENT")) == 1


def test_idempotency_key_is_deterministic():
    a = idempotency_key("h", "N1", "reattempt", {"date": "2026-12-26", "slot": "evening"})
    b = idempotency_key("h", "N1", "reattempt", {"slot": "evening", "date": "2026-12-26"})
    assert a == b and a.startswith("ndr-")
