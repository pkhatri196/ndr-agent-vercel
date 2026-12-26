# Discovery note: Dellivery NDR rescue pilot

## Users
| User | Need |
|---|---|
| **COD customer** whose delivery failed (north India: Hinglish in Roman script; UP/Bihar, older customers: Hindi in Devanagari; Tamil Nadu: Tamil) | A quick, plain way to fix the delivery in their own language, without a phone call |
| **NDR desk agent** (40 people, Gurugram; lead: Fatima) | See every conversation, step in on hard ones, stop cold-calling from a spreadsheet |
| **Ops head** (Ritu) | Lower RTO rate, know how many were rescued and the cost per rescue (needs a story for finance above ₹10) |
| **TMS team** (Karan) | No load spikes, no duplicate re-attempts (couriers get penalised) |
| **Brands** (~2,000 D2C) | Fewer RTOs (₹150–200 each), and nobody promising refunds, discounts or free delivery in their name |

## Today's process
Courier marks the NDR in the TMS → shipment appears on the desk spreadsheet → an agent phones the customer. They reach **~35%**, often **after** the courier has already marked the shipment for return. Outcomes are typed back into the TMS by hand. RTO rate on pilot brands: **31%**.

## What we're building
NDR from the TMS (polled every minute by an external scheduler; the webhook is a fast path only, because it drops events) → agent opens a chat in the customer's language, picks the opening by failure reason → collects one structured outcome → confirms it back → writes it to the TMS idempotently → every step goes onto a per-shipment timeline → the desk sees it all in a console and can take over.

| Reason code (share of 2,000) | Agent goal | TMS write |
|---|---|---|
| CUSTOMER_NOT_REACHABLE (38%) | New day + slot | `reattempt` |
| ADDRESS_ISSUE (23%) | House no. + landmark + pincode; pincode checked first | `address` |
| FUTURE_DELIVERY_REQUESTED (14%) | Day + slot within the allowed window | `reattempt` |
| CUSTOMER_REFUSED (13%) | Understand why; if "not ordered" / "don't want it" and they insist → RTO | `rto` |
| COD_NOT_READY (12%) | Offer the online-payment switch (TMS sends the link) | `payment-mode` |

Cross-cutting: STOP → `opt-out` and silence forever; abuse → polite close, no write; off-topic → steer back; discount/refund requests → decline politely, no promise; no reply → **one** reminder, then hand to the desk.

## Success metrics
| Metric | Definition | Baseline → 4-week target |
|---|---|---|
| **RTO rate** (north star) | RTO ÷ NDR shipments, pilot brands | 31% → **< 24%** |
| **Re-attempt success** | Delivered on the scheduled re-attempt ÷ re-attempts scheduled | ? → **> 70%** |
| **Median time to resolve** | NDR created → outcome written to the TMS | hours/days → **< 2 h** |
| Contact rate | Customers who replied ÷ NDRs messaged | 35% (phone) → track |
| Rescued % | (reattempt + address + prepaid) ÷ contacted | track |
| Time to first message | NDR created → first message | **< 30 min** (brief) |
| Cost per rescued shipment | (LLM + messaging + infra) ÷ rescued | **≤ ₹10** |
| Guardrails | Duplicate re-attempts, messages after STOP, promises made, PII in LLM logs | **0** |

**Week 1 of a real rollout:** time to first message, reply rate by language, outcome accuracy (desk audits 50 chats a day), takeover rate and reasons, duplicate writes (must stay 0), TMS error/retry rate, cost per rescue. RTO and re-attempt success lag by 3–7 days, so in week 1 they are only leading indicators.

## Scope (pilot)
- Web chat in WhatsApp style (the real WhatsApp Business API needs Meta approval and template sign-off, which takes weeks).
- English, Hinglish, Hindi (Devanagari), Tamil (Tamil script); the agent replies in the customer's language and script.
- Five reason codes above; one reminder; STOP opt-out; human takeover; metrics; per-brand config (tone, allowed actions, languages).
- Rules-first understanding with an optional LLM (Groq) that only extracts intent and slots. It never writes to the TMS and never writes the reply text.

## Non-scope
Voice calls; real WhatsApp/SMS delivery; payment collection (the TMS sends the link); re-attempts beyond 3 days or on Sundays; changing the order, item or price; refunds and disputes; courier-side changes; analytics beyond the console.

## Risks and mitigations
| Risk | Mitigation |
|---|---|
| **Double re-attempt** when the TMS loses the response to a write that succeeded | Stable `Idempotency-Key` per NDR + action, saved before sending and reused on every retry; check the shipment before giving up; never more than one reschedule per NDR. (Probed: the TMS dedupes only on the key; a new key books a second re-attempt.) |
| TMS flaky (5xx) and rate-limited (30/min/key, `Retry-After` in seconds) | Shared token bucket in the DB, backoff with jitter, honour `Retry-After`, paginated polling |
| Wrong outcome (e.g. wrong day) | Agent repeats the outcome back and writes only after a "yes"; IST date maths; TMS window validated before the call; desk audit queue |
| Wrong/unserviceable pincode | `GET /v1/pincodes` before the address write; ask again on `valid:false` or `serviceable:false` |
| PII leaking to third-party AI (legal) | Names, phones, addresses and pincodes replaced by tokens before any LLM call and in logs; LLM optional |
| False promises (refunds/discounts) | Replies come only from vetted templates; outbound filter blocks promise words |
| Messaging after STOP | Opt-out written to the TMS and stored locally; every send checks it, reminders included |
| "Not ordered" may be a family member's order | Ask once; if they insist, mark RTO and don't argue (ops instruction) |
| Language mis-detection | Script detection + Hinglish word list + the NDR's `preferred_language`; follow the customer if they switch |
