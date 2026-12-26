"""In-memory fake of Dellivery's TMS that mimics the real sandbox, including its bad days.

Failure knobs:
  fail_rate        - probability of a 500 *before* processing
  lost_rate        - probability the write is APPLIED but a 500 is returned (lost response)
  rate_limit       - max requests per window before 429 + Retry-After
"""
from __future__ import annotations

import json
import random
from datetime import date, datetime, timedelta, timezone

import httpx

IST = timezone(timedelta(hours=5, minutes=30))


class FakeTMS:
    def __init__(self, *, fail_rate=0.0, lost_rate=0.0, rate_limit=None, seed=7, today: date | None = None,
                 lose_replays=False, api_key="tms_testkey123456"):
        self.api_key = api_key
        self.fail_rate, self.lost_rate, self.rate_limit = fail_rate, lost_rate, rate_limit
        self.lose_replays = lose_replays
        self.rng = random.Random(seed)
        self.today = today or datetime.now(timezone.utc).astimezone(IST).date()
        self.ndrs: dict[str, dict] = {}
        self.shipments: dict[str, dict] = {}
        self.idem: dict[str, tuple[int, dict]] = {}
        self.window_count = 0
        self.requests: list[tuple[str, str]] = []
        self.write_log: list[tuple[str, str, dict]] = []  # (awb, action, payload) actually applied

    # ------------------------------------------------------------- seeding
    def add_ndr(self, awb: str, reason_code: str, language: str | None = "en", name="Asha Verma", ndr_id=None) -> dict:
        ndr = {
            "ndr_id": ndr_id or f"NDR{awb}", "awb": awb, "brand": "Plum", "reason_code": reason_code,
            "courier_remark": "test", "attempt_no": 1, "attempted_at": datetime.now(timezone.utc).isoformat(),
            "payment_mode": "COD", "cod_amount": 499,
            "customer": {"name": name, "phone": "9" + str(abs(hash(awb)) % 10**9).zfill(9), "preferred_language": language},
            "address": {"line1": "12, MG Road", "city": "Delhi", "pincode": "110001"},
            "items": [{"sku": "S1", "name": "Kurta", "qty": 1}], "status": "open",
        }
        self.ndrs[awb] = ndr
        self.shipments[awb] = {"awb": awb, "brand": "Plum", "status": "NDR", "payment_mode": "COD", "cod_amount": 499,
                               "address": dict(ndr["address"]), "next_attempt": None, "opted_out": False,
                               "timeline": [{"at": ndr["attempted_at"], "event": "DELIVERY_FAILED", "detail": reason_code}],
                               "payment_link": None}
        return ndr

    def events(self, awb: str, event: str) -> list[dict]:
        return [e for e in self.shipments[awb]["timeline"] if e["event"] == event]

    # ----------------------------------------------------------- transport
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=self.transport(), base_url="https://tms.test")

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.requests.append((req.method, req.url.path))
        if req.headers.get("authorization", "") != f"Bearer {self.api_key}":
            return _err(401, "UNAUTHORIZED", "Missing or invalid API key")
        if self.rate_limit is not None:
            self.window_count += 1
            if self.window_count > self.rate_limit:
                self.window_count = 0  # the "window" resets once a 429 is served
                return httpx.Response(429, headers={"retry-after": "1"}, json={"error": {"code": "RATE_LIMITED", "message": "Too many requests"}})
        if self.rng.random() < self.fail_rate:
            return _err(500, "INTERNAL", "boom")

        path = req.url.path
        if req.method == "GET" and path == "/v1/ndr":
            return self._list(req)
        if req.method == "GET" and path.startswith("/v1/shipments/"):
            awb = path.split("/")[3]
            return httpx.Response(200, json=self.shipments[awb]) if awb in self.shipments else _err(404, "NOT_FOUND", "no")
        if req.method == "GET" and path.startswith("/v1/pincodes/"):
            pin = path.split("/")[3]
            valid = len(pin) == 6 and pin.isdigit()
            return httpx.Response(200, json={"pincode": pin, "valid": valid, "serviceable": valid and not pin.startswith("99")})
        if req.method == "POST" and path.startswith("/v1/shipments/"):
            return self._write(req)
        if req.method == "POST" and path == "/v1/sandbox/ndr":
            body = json.loads(req.content or b"{}")
            awb = f"SBX{len(self.ndrs) + 1:05d}"
            ndr = self.add_ndr(awb, body.get("reason_code", "CUSTOMER_NOT_REACHABLE"), body.get("language", "en"),
                               name=body.get("customer_name", "Asha Verma"))
            return httpx.Response(201, json=ndr)
        return _err(404, "NOT_FOUND", "no route")

    def _list(self, req):
        q = req.url.params
        if "awb" in q:
            d = [self.ndrs[q["awb"]]] if q["awb"] in self.ndrs else []
            return httpx.Response(200, json={"data": d, "page": 1, "per_page": 1, "total": len(d), "next_page": None})
        items = [n for n in self.ndrs.values() if not q.get("status") or n["status"] == q["status"]]
        page, per = int(q.get("page", 1)), int(q.get("per_page", 50))
        chunk = items[(page - 1) * per: page * per]
        nxt = page + 1 if page * per < len(items) else None
        return httpx.Response(200, json={"data": chunk, "page": page, "per_page": per, "total": len(items), "next_page": nxt})

    def _write(self, req):
        _, _, _, awb, action = req.url.path.split("/")
        body = json.loads(req.content or b"{}")
        key = req.headers.get("idempotency-key")
        if key and key in self.idem:
            code, resp = self.idem[key]
            if self.lose_replays:
                return _err(502, "BAD_GATEWAY", "lost response")
            return httpx.Response(code, json=resp)
        sh = self.shipments.get(awb)
        if sh is None:
            return _err(404, "NOT_FOUND", "no shipment")
        code, resp = self._apply(sh, action, body)
        if key and code == 200:
            self.idem[key] = (code, resp)
        if code == 200 and self.rng.random() < self.lost_rate:
            return _err(502, "BAD_GATEWAY", "lost response")  # applied, but caller never hears
        return httpx.Response(code, json=resp)

    def _apply(self, sh, action, body):
        now = datetime.now(timezone.utc).isoformat()
        if action == "reattempt":
            if body.get("slot") not in {"morning", "afternoon", "evening"}:
                return 422, {"error": {"code": "BAD_SLOT", "message": "slot must be morning, afternoon or evening"}}
            try:
                d = date.fromisoformat(body.get("date", ""))
            except ValueError:
                return 422, {"error": {"code": "BAD_DATE", "message": "bad date"}}
            if not (self.today <= d <= self.today + timedelta(days=3)):
                return 422, {"error": {"code": "BAD_DATE", "message": "date out of range"}}
            if d.weekday() == 6:
                return 422, {"error": {"code": "SUNDAY", "message": "No deliveries on Sunday"}}
            sh["status"], sh["next_attempt"] = "REATTEMPT_SCHEDULED", {"date": body["date"], "slot": body["slot"]}
            sh["timeline"].append({"at": now, "event": "REATTEMPT_SCHEDULED", "detail": f"{body['date']} {body['slot']}"})
        elif action == "address":
            pin = str(body.get("pincode", ""))
            if not (len(pin) == 6 and pin.isdigit()):
                return 422, {"error": {"code": "BAD_PINCODE", "message": "pincode must be 6 digits"}}
            if pin.startswith("99"):
                return 422, {"error": {"code": "NOT_SERVICEABLE", "message": "We do not deliver to this pincode"}}
            sh["address"] = {k: body.get(k) for k in ("line1", "landmark", "city", "pincode") if body.get(k)}
            sh["timeline"].append({"at": now, "event": "ADDRESS_UPDATED", "detail": f"{body.get('line1')}, {pin}"})
        elif action == "payment-mode":
            sh["payment_mode"], sh["payment_link"] = "PREPAID_PENDING", f"https://pay.test/{sh['awb']}"
            sh["timeline"].append({"at": now, "event": "PAYMENT_LINK_SENT", "detail": sh["payment_link"]})
        elif action == "rto":
            sh["status"] = "RTO_CONFIRMED"
            sh["timeline"].append({"at": now, "event": "RTO_CONFIRMED", "detail": body.get("reason", "")})
        elif action == "opt-out":
            sh["opted_out"] = True
            sh["timeline"].append({"at": now, "event": "CUSTOMER_OPTED_OUT", "detail": ""})
        self.ndrs[sh["awb"]]["status"] = "closed"
        self.write_log.append((sh["awb"], action, body))
        return 200, {k: sh.get(k) for k in ("awb", "status", "next_attempt", "address", "payment_mode", "payment_link", "opted_out")}


def _err(code, c, m):
    return httpx.Response(code, json={"error": {"code": c, "message": m}})
