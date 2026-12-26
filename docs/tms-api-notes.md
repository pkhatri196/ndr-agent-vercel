# TMS sandbox: observed behaviour (probed 2026-12-25)

Base: `https://d2fx6o52qv8n2b.cloudfront.net`, header `Authorization: Bearer <api_key>`.

- `POST /v1/sandbox/tenants {"name"}` → `201 {"tenant_id","api_key","ndr_events":2000}`.
- Errors: `{"error":{"code","message"}}`. Missing key → `UNAUTHORIZED`.
- Rate limit: 30 req/min/key → `429 RATE_LIMITED`, header `retry-after: <seconds>`.
- `GET /v1/ndr?status=open|closed&page=&per_page=` → `{"data":[ndr],"page","per_page","total","next_page"}`; `?awb=` adds `"status":"open|closed"` on each item.
- NDR: `ndr_id, awb, brand, reason_code, courier_remark, attempt_no, attempted_at, payment_mode, cod_amount, customer{name,phone,preferred_language: hi|en|ta|null}, address{line1,city,pincode}, items[]`.
- Reason codes: `CUSTOMER_NOT_REACHABLE, ADDRESS_ISSUE, FUTURE_DELIVERY_REQUESTED, CUSTOMER_REFUSED, COD_NOT_READY`.
- `GET /v1/shipments/{awb}` → `{awb, brand, status (NDR|REATTEMPT_SCHEDULED|RTO_CONFIRMED…), payment_mode (COD|PREPAID_PENDING), address, next_attempt{date,slot}|null, opted_out, timeline[{at,event,detail}], payment_link}`.
  Timeline events: `DELIVERY_FAILED, REATTEMPT_SCHEDULED, ADDRESS_UPDATED, PAYMENT_LINK_SENT, RTO_CONFIRMED, CUSTOMER_OPTED_OUT`.
- Writes return the shipment summary (no timeline). Validation → 422: `SUNDAY`, `BAD_DATE` ("date must be between <today> and <today+3>"), `BAD_SLOT`, `BAD_PINCODE` (not 6 digits), `NOT_SERVICEABLE`.
- `GET /v1/pincodes/{pin}` → `{"pincode","valid","serviceable"}` (200 even when invalid).
- **Idempotency:** dedupes on the key alone: the same key with a different body returns the first response. A new key creates a **second** `REATTEMPT_SCHEDULED`. The TMS itself does not block double booking.
- Writing an NDR closes it (`status: closed` in `/v1/ndr`).
- `POST /v1/sandbox/ndr {reason_code, language, customer_name}` → 201 new NDR (awb prefix `DLVS`).
