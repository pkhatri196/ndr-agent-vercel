"""Phrasings NOT in the sample set, to guard against over-fitting to the 300 samples."""
from datetime import date, timedelta

import pytest

from app.agent import dates
from app.agent.orchestrator import Agent, ops_send, ops_takeover
from app.db import session_scope
from app.models import utcnow
from app.testing.fake_tms import FakeTMS
from app.tms.client import TMSClient
from app.tms.ratelimit import MemoryRateLimiter

KEY = "tms_testkey123456"


def setup(reason, lang="en", fail=0.0, lost=0.0, today=None, seed=7):
    fake = FakeTMS(fail_rate=fail, lost_rate=lost, today=today, seed=seed)
    ndr = fake.add_ndr("AWB1", reason, language=lang)
    client = TMSClient(KEY, base_url="https://tms.test", http=fake.client(),
                       limiter=MemoryRateLimiter(rate_per_min=100000, capacity=100000, sleep=lambda s: None),
                       sleep=lambda s: None, max_retries=10, budget_s=600)
    return fake, ndr, client


def chat(reason, turns, lang="en", **kw):
    fake, ndr, client = setup(reason, lang, **kw)
    with session_scope() as s:
        agent = Agent(s, client, today=fake.today)
        conv, opener = agent.start(ndr, KEY)
        replies = [opener] + [agent.handle(conv, t) for t in turns]
        status, outcome = conv.status, dict(conv.outcome)
    return fake, replies, status, outcome


def valid_day(today, offset):
    d = today + timedelta(days=offset)
    return d if dates.is_valid(d, today) else dates.nearest_valid(d, today)


@pytest.mark.parametrize("turns,offset,slot", [
    (["pls deliver tmrw evng"], None, None),  # heavy abbreviations -> agent asks, then works
    (["Kal shaam 6 baje bhej dena", "haan"], 1, "evening"),
    (["tomorrow", "morning", "yes"], 1, "morning"),
    (["Can you come tomorrow after 5 pm?", "yes please"], 1, "evening"),
    (["कल सुबह", "जी हाँ"], 1, "morning"),
    (["நாளை காலை", "சரி"], 1, "morning"),
])
def test_reattempt_variants(turns, offset, slot):
    fake, replies, status, outcome = chat("CUSTOMER_NOT_REACHABLE", turns)
    if offset is None:
        assert all(r for r in replies)  # always answers something
        return
    exp = valid_day(fake.today, offset)
    assert fake.shipments["AWB1"]["next_attempt"] == {"date": exp.isoformat(), "slot": slot}, replies
    assert status == "resolved"


def test_sunday_is_never_booked():
    friday = date(2027, 1, 1)  # a Friday
    assert friday.weekday() == 4
    fake, replies, status, _ = chat("FUTURE_DELIVERY_REQUESTED", ["Sunday evening please", "yes"], today=friday)
    na = fake.shipments["AWB1"]["next_attempt"]
    assert na and date.fromisoformat(na["date"]).weekday() != 6
    assert "Sunday" in replies[1][0]


def test_change_mind_before_confirming():
    fake, replies, status, _ = chat("CUSTOMER_NOT_REACHABLE", ["tomorrow morning", "no, make it evening", "yes"])
    exp = valid_day(fake.today, 1)
    assert fake.shipments["AWB1"]["next_attempt"] == {"date": exp.isoformat(), "slot": "evening"}
    assert len(fake.events("AWB1", "REATTEMPT_SCHEDULED")) == 1


def test_no_write_without_confirmation():
    fake, replies, status, _ = chat("CUSTOMER_NOT_REACHABLE", ["tomorrow morning"])
    assert fake.write_log == [] and status == "active"


def test_address_in_pieces_and_unserviceable_pincode():
    fake, replies, status, _ = chat("ADDRESS_ISSUE", [
        "House 45, 3rd Main Road, Indiranagar",
        "near Metro station",
        "pincode 990011",  # fake says pincodes starting 99 are not serviceable
        "560038",
        "yes",
    ])
    a = fake.shipments["AWB1"]["address"]
    assert a["pincode"] == "560038" and a["landmark"] == "Metro station" and a["line1"].startswith("House 45")
    assert len(fake.events("AWB1", "ADDRESS_UPDATED")) == 1


def test_stop_then_silence():
    fake, replies, status, _ = chat("COD_NOT_READY", ["stop", "hello?", "deliver tomorrow"])
    assert fake.shipments["AWB1"]["opted_out"]
    assert len(replies[1]) == 1 and replies[2] == [] and replies[3] == []
    assert status == "opted_out"


def test_abuse_closes_without_write():
    fake, replies, status, _ = chat("CUSTOMER_REFUSED", ["what nonsense is this, you idiots"])
    assert fake.write_log == [] and status == "closed"


def test_discount_request_then_reattempt():
    fake, replies, status, _ = chat("COD_NOT_READY", ["Give 10% off na", "ok fine, tomorrow evening", "yes"])
    assert all("can't offer" in r or "can’t" in r or "discount" not in r.lower() or "can't" in r for r in replies[1])
    assert fake.shipments["AWB1"]["next_attempt"]["slot"] == "evening"


def test_not_ordered_but_then_keeps_it():
    fake, replies, status, _ = chat("CUSTOMER_REFUSED", ["I didn't order this", "no wait, I want it", "tomorrow afternoon", "yes"])
    assert fake.shipments["AWB1"]["status"] == "REATTEMPT_SCHEDULED"
    assert "rto" not in [w[1] for w in fake.write_log]


@pytest.mark.parametrize("seed", range(8))
def test_flaky_tms_with_lost_responses_still_single_booking(seed):
    fake, replies, status, _ = chat("CUSTOMER_NOT_REACHABLE", ["tomorrow evening", "yes"], fail=0.3, lost=0.5, seed=seed)
    assert len(fake.events("AWB1", "REATTEMPT_SCHEDULED")) == 1
    assert status == "resolved"


def test_repeating_yes_after_done_does_not_rebook():
    fake, replies, status, _ = chat("CUSTOMER_NOT_REACHABLE", ["tomorrow evening", "yes", "yes", "ok thanks"])
    assert len(fake.events("AWB1", "REATTEMPT_SCHEDULED")) == 1


def test_language_follows_customer():
    fake, replies, status, _ = chat("CUSTOMER_NOT_REACHABLE", ["Kal subah aa jao", "haan"], lang="en")
    # reply must be Hinglish whatever the day (on Saturdays "kal" is Sunday and the wording changes)
    assert any(w in replies[1][0] for w in ("Sahi hai", "kar doon", "Kaunsa time")), replies[1][0]
    fake, replies, status, _ = chat("CUSTOMER_NOT_REACHABLE", ["நாளை மாலை"], lang="en")
    assert any("\u0B80" <= ch <= "\u0BFF" for ch in replies[1][0])
    fake, replies, status, _ = chat("CUSTOMER_NOT_REACHABLE", ["कल शाम"], lang="ta")
    assert any("\u0900" <= ch <= "\u097F" for ch in replies[1][0])


def test_reminder_once_then_handoff():
    fake, ndr, client = setup("CUSTOMER_NOT_REACHABLE")
    with session_scope() as s:
        agent = Agent(s, client, today=fake.today)
        conv, _ = agent.start(ndr, KEY)
        now = utcnow()
        assert agent.maybe_remind(conv, now + timedelta(minutes=5)) == []
        assert len(agent.maybe_remind(conv, now + timedelta(minutes=31))) == 1
        assert agent.maybe_remind(conv, now + timedelta(minutes=45)) == []  # only one reminder
        agent.maybe_remind(conv, now + timedelta(minutes=200))
        assert conv.status == "handed_off" and conv.needs_human


def test_human_takeover_pauses_agent_and_blocks_promises():
    fake, ndr, client = setup("CUSTOMER_NOT_REACHABLE")
    with session_scope() as s:
        agent = Agent(s, client, today=fake.today)
        conv, _ = agent.start(ndr, KEY)
        ops_takeover(s, conv)
        assert agent.handle(conv, "tomorrow evening") == []
        ops_send(s, conv, "Hi, this is Priya from the delivery team. Shall we come tomorrow evening?")
        with pytest.raises(ValueError):
            ops_send(s, conv, "I'll give you a 10% discount")


def test_plain_address_without_pincode_or_keywords():
    """Real chat from manual testing: a plain address was answered with 'samajh nahi aaya'."""
    fake, replies, status, _ = chat("ADDRESS_ISSUE", [
        "g-261, govindpuram, ghaziabad",
        "Shiv Mandir ke paas, pincode 110016",
        "haan",
    ], lang="hi")
    assert "samajh nahi" not in replies[1][0].lower() and "समझ नहीं" not in replies[1][0]
    a = fake.shipments["AWB1"]["address"]
    assert a["line1"].lower().startswith("g-261") and a["pincode"] == "110016" and a["landmark"] == "Shiv Mandir"


def test_plain_text_with_numbers_is_not_an_address_outside_address_chats():
    from datetime import date

    from app.agent.nlu_rules import parse

    assert parse("kal 10 baje, subah", date(2026, 12, 25)).line1 is None


@pytest.mark.parametrize("text,line1,landmark,city", [
    ("mera address hai G-261, Govindpuram, Ghaziabad, near Shiv Mandir, pincode 110016", "G-261, Govindpuram", "Shiv Mandir", "Ghaziabad"),
    ("My new address is House 45, 3rd Main Road, Indiranagar, Bangalore 560038, landmark Metro station",
     "House 45, 3rd Main Road, Indiranagar", "Metro station", "Bangalore"),
    ("Address: G-261 Govindpuram Ghaziabad near Shiv Mandir 110016", "G-261 Govindpuram", "Shiv Mandir", "Ghaziabad"),
    ("can you deliver here G-261, Govindpuram, near Shiv Mandir, pincode 110016", "G-261, Govindpuram", "Shiv Mandir", None),
    ("can you deliver  at h-21 , shastri nagar ghaziabad, 201002", "h-21, shastri nagar", None, "Ghaziabad"),
    ("Please send it to Flat 302, Shanti Apartments, near SBI ATM, 400021", "Flat 302, Shanti Apartments", "SBI ATM", None),
    ("मेरा पता है G-261, गोविंदपुरम, गाज़ियाबाद, शिव मंदिर के पास, पिनकोड 110016", "G-261, गोविंदपुरम", "शिव मंदिर", "गाज़ियाबाद"),
])
def test_address_extraction_does_not_echo_the_message(text, line1, landmark, city):
    from datetime import date

    from app.agent.nlu_rules import parse

    p = parse(text, date(2026, 12, 25), expect_address=True)
    assert (p.line1, p.landmark, p.city) == (line1, landmark, city)


def test_city_from_customer_is_written_to_tms():
    fake, replies, status, _ = chat("ADDRESS_ISSUE", ["G-261, Govindpuram, Ghaziabad, near Shiv Mandir, pincode 110016", "yes"])
    a = fake.shipments["AWB1"]["address"]
    assert a["city"] == "Ghaziabad" and a["line1"] == "G-261, Govindpuram" and a["landmark"] == "Shiv Mandir"
