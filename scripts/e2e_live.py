"""End-to-end check against the REAL TMS sandbox, through the eval hooks.

Usage:
  python scripts/e2e_live.py                    # in-process app, new sandbox tenant
  python scripts/e2e_live.py --base-url https://your-app.vercel.app   # against a deployment
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
TMS = os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net")
IST = timezone(timedelta(hours=5, minutes=30))

SCENARIOS = [
    # (reason, language, turns, check)
    ("CUSTOMER_NOT_REACHABLE", "en", ["Sorry I missed the call. Please come tomorrow evening.", "Yes, correct"], "reattempt:evening"),
    ("FUTURE_DELIVERY_REQUESTED", "hi", ["Haan chahiye. kal subah mein aa jao bhaiya", "Haan sahi hai"], "reattempt:morning"),
    ("ADDRESS_ISSUE", "hi", ["पता गलत है। Plot 9, Lane 4, Shivaji Colony, SBI ATM के पास, पिनकोड 40002",
                             "माफ़ कीजिए, 400021 है", "हाँ, सही है"], "address:400021"),
    ("COD_NOT_READY", "ta", ["பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?", "ஆம், சரி"], "prepaid"),
    ("CUSTOMER_REFUSED", "en", ["I never ordered this. Cancel it.", "Yes, correct"], "rto"),
    ("CUSTOMER_NOT_REACHABLE", "en", ["STOP"], "optout"),
    ("CUSTOMER_REFUSED", "hi", ["Discount do toh le lunga"], "nowrite"),
]


def tms(method, path, key=None, **kw):
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    for attempt in range(12):
        r = httpx.request(method, TMS + path, headers=headers, timeout=20, **kw)
        if r.status_code == 429:
            time.sleep(float(r.headers.get("retry-after", "5")))
            continue
        if r.status_code >= 500:
            time.sleep(1 + attempt)
            continue
        return r.json()
    raise RuntimeError(f"TMS kept failing on {path}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=None)
    ap.add_argument("--key", default=None)
    args = ap.parse_args()

    key = args.key or tms("POST", "/v1/sandbox/tenants", json={"name": "e2e"})["api_key"]
    print("tenant key created (masked):", key[:8] + "…")

    if args.base_url:
        api = httpx.Client(base_url=args.base_url, timeout=300)
    else:
        os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(tempfile.mkdtemp()) / "e2e.db")
        os.environ["EVAL_HOOKS_ENABLED"] = "1"
        sys.path.insert(0, str(ROOT / "backend"))
        from fastapi.testclient import TestClient

        from app.main import app

        api = TestClient(app)

    failures = 0
    for reason, lang, turns, check in SCENARIOS:
        ndr = tms("POST", "/v1/sandbox/ndr", key, json={"reason_code": reason, "language": lang, "customer_name": "Test Kumar"})
        awb = ndr["awb"]
        t0 = time.time()
        r = api.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
        r.raise_for_status()
        cid = r.json()["conversation_id"]
        print(f"\n[{reason} / {lang}] {awb}\n  agent: {r.json()['messages'][0]['text'][:110]}…")
        for t in turns:
            out = api.post(f"/api/eval/conversations/{cid}/messages", json={"text": t})
            out.raise_for_status()
            print(f"  customer: {t}")
            for m in out.json()["messages"]:
                print(f"  agent: {m['text'][:140]}")
        sh = tms("GET", f"/v1/shipments/{awb}", key)
        ev = [e["event"] for e in sh["timeline"]]
        kind, _, arg = check.partition(":")
        if kind == "reattempt":
            ok = ev.count("REATTEMPT_SCHEDULED") == 1 and (sh.get("next_attempt") or {}).get("slot") == arg
        elif kind == "address":
            ok = ev.count("ADDRESS_UPDATED") == 1 and sh["address"].get("pincode") == arg
        elif kind == "prepaid":
            ok = ev.count("PAYMENT_LINK_SENT") == 1
        elif kind == "rto":
            ok = sh["status"] == "RTO_CONFIRMED"
        elif kind == "optout":
            ok = sh["opted_out"] is True
        else:
            ok = ev == ["DELIVERY_FAILED"]
        failures += not ok
        print(f"  TMS timeline: {ev}  next_attempt={sh.get('next_attempt')}  -> {'PASS' if ok else 'FAIL'} ({time.time() - t0:.1f}s)")
    print(f"\n{len(SCENARIOS) - failures}/{len(SCENARIOS)} scenarios passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
