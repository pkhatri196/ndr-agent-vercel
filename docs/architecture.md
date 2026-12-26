# Architecture

## 1. System overview

```
                         ┌──────────────────────── Mock TMS (flaky, 30 req/min/key) ────────────────────────┐
                         │  GET /v1/ndr (paginated)   GET /v1/shipments/{awb}   GET /v1/pincodes/{pin}      │
                         │  POST /v1/shipments/{awb}/reattempt|address|payment-mode|rto|opt-out             │
                         └───────▲───────────────────────────────▲──────────────────────────┬───────────────┘
                                 │ reads (poll, verify)          │ idempotent writes         │ webhook ndr.created
                                 │                               │                           ▼ (fast path, may drop)
 scheduler (see §7) ────────▶ /api/cron/tick          ┌─────────┴──────────┐        /api/webhooks/tms
   poll NDRs · reminders ·     │                       │  TMS client        │                │
   retry pending writes        ▼                       │  rate limit · retry│                │
                        ┌────────────────────────────┐ │  pagination ·      │                │
 Customer (web chat) ──▶│  Orchestrator (per turn)   │─▶  Idempotency-Key   │                │
 Graders (/api/eval) ──▶│  NLU → policy → reply      │ └─────────▲──────────┘                │
                        │  → confirm → execute write │           │                           │
                        └──────┬─────────────────────┘    Executor (outbox, reconcile)       │
                               ▼                                                             │
                        ┌──────────────────────────────────────────────────────────────┐     │
                        │ Postgres (Neon) / SQLite locally                             │◀────┘
                        │ shipments · conversations · messages · events · outbox ·     │
                        │ rate_buckets · opt_outs · tenant_keys · kv                   │
                        └──────▲───────────────────────────────────────────────────────┘
                               │
 NDR desk ─▶ Ops console (/ops) ─▶ /api/ops/*  list · filters · conversation · timeline · takeover · metrics
```

One FastAPI app serves every API route. One React app (Vite) serves the customer chat, the home/demo page and the ops console. On Vercel the API runs as a single Python serverless function (`api/index.py`), and the React build is served by the CDN.

## 2. Components

| Component | Code | Responsibility |
|---|---|---|
| Config | [backend/app/config.py](../backend/app/config.py) | All settings from env vars / `.env` (DB URL, Groq key, TMS key, flags) |
| TMS client | [backend/app/tms/client.py](../backend/app/tms/client.py) | HTTP to the TMS: rate limit, retry with backoff, `Retry-After`, pagination, error typing (`TMSRejected` = 4xx, never retried; `TMSUnavailable` = gave up, the write *may* have landed) |
| Rate limiter | [backend/app/tms/ratelimit.py](../backend/app/tms/ratelimit.py) | Token bucket per API key. Postgres-backed (shared by all serverless instances); in-memory when on SQLite |
| Executor | [backend/app/actions/executor.py](../backend/app/actions/executor.py) | Every TMS write: outbox row, deterministic Idempotency-Key, reconcile, double-booking guard |
| NLU (rules) | [backend/app/agent/nlu_rules.py](../backend/app/agent/nlu_rules.py) | Language detection; intents (stop, abuse, discount, off-topic, rto, prepaid, yes/no); slots (day, slot, line1, landmark, pincode) for en / Hinglish / Hindi / Tamil |
| NLU (LLM, optional) | [backend/app/agent/nlu_llm.py](../backend/app/agent/nlu_llm.py) | Groq fallback only when rules find nothing; input PII-masked; output is a classification, never text |
| Orchestrator | [backend/app/agent/orchestrator.py](../backend/app/agent/orchestrator.py) | Conversation state machine, routing per failure reason, confirm-back, write execution, reminders, hand-off, ops actions |
| Templates | [backend/app/agent/templates.py](../backend/app/agent/templates.py) | Every customer-facing sentence, pre-approved, in 4 languages/scripts |
| Date rules | [backend/app/agent/dates.py](../backend/app/agent/dates.py) | IST window today..+3, no Sundays, nearest valid day |
| Safety | [backend/app/agent/safety.py](../backend/app/agent/safety.py) | PII masking (logs + LLM input), promise filter, STOP detection |
| Brand config | [backend/app/brands.yaml](../backend/app/brands.yaml) | Tone, allowed actions, languages per brand |
| Services | [backend/app/services.py](../backend/app/services.py) | Polling with a DB cursor, reminder sweep, cron tick, metrics |
| HTTP API | [backend/app/api/](../backend/app/api/) | `eval` (grader hooks), `chat` (customer), `ops` (console), `cron`, `webhooks` (TMS) |
| Frontend | [frontend/src/](../frontend/src/) | `Chat.tsx` (WhatsApp-style), `Ops.tsx` (console), `Home.tsx` (demo launcher) |

## 3. Conversation lifecycle

```
NDR read from TMS ──▶ start(): upsert shipment, pick language (NDR preferred_language),
                      opener for the failure reason + "reply STOP" hint
        │
        ▼
 customer message ──▶ parse (rules → optional LLM) ──▶ priority checks:
        STOP ............................ opt-out write, one confirmation, silence forever
        abuse ........................... polite close, no write, flag for ops
        discount / refund ask ........... decline (no promise), offer re-attempt / prepaid / return
        pending proposal + "yes" ........ EXECUTE the write
        pending proposal + "no" ......... ask what to change
        cancel / not ordered ............ propose RTO          ─┐
        pay online / UPI ................ propose prepaid       │  each proposal is repeated
        address details ................. validate pincode,    │  back to the customer and
                                          ask for missing parts ├─ written ONLY after "yes"
        day and/or slot ................. ask for the missing  │
                                          half, fix Sunday/window ─┘
        off-topic ....................... steer back (3rd time → ops)
        not understood .................. clarify (3rd time → ops)
        │
 silence ──▶ scheduler tick or open console: one reminder after REMINDER_MINUTES, then hand-off to ops
            (with no scheduler and no console open, this waits for the daily Vercel Cron)
```

Conversation `status`: `active` → `resolved` | `closed` (abuse) | `opted_out` | `handed_off` (to ops; resumes if the customer replies) | `pending_write` (TMS unreachable, write queued for retry). `human_mode` pauses the agent while ops is typing.

| Failure reason | Opener asks for | Typical outcome → TMS write |
|---|---|---|
| CUSTOMER_NOT_REACHABLE | Still want it? Day + slot | `reattempt {date, slot}` |
| ADDRESS_ISSUE | House no., street, landmark, 6-digit pincode | `address {line1, landmark, city, pincode}` |
| FUTURE_DELIVERY_REQUESTED | Day + slot | `reattempt` |
| CUSTOMER_REFUSED | What went wrong? Re-deliver or return | `rto {reason}` or `reattempt` |
| COD_NOT_READY | Pay online, or a new day for cash | `payment-mode {mode: prepaid}` or `reattempt` |

## 4. Write-back and idempotency

The TMS dedupes **only on the `Idempotency-Key` header**. We probed it: a second request with a new key books a second re-attempt. The TMS also sometimes loses the response to a write that succeeded. So every write follows this path:

```
1. guard      re-attempt already confirmed for this NDR? → skip (no second booking, ever)
2. key        key = "ndr-" + sha256(tenant | ndr_id | action | canonical(payload))
3. persist    outbox row {key, action, payload, status=pending}  ── COMMIT before any network call
4. send       POST with Idempotency-Key; on 5xx/timeout retry with the SAME key (the TMS replays the result)
5. outcome    200 → confirmed · 4xx → rejected (re-ask the customer, e.g. new pincode/day)
              retries exhausted → GET /v1/shipments/{awb}: if the change is visible → confirmed (reconciled)
                                   else → stays pending; cron resends with the original key
6. timeline   tms_write_attempt / success / rejected / unconfirmed / reconciled events
```

Because the key is derived from the outcome, not from the request, a grader re-sending a message, a serverless retry, or a cron resend all reuse the same key and cannot double-book.

## 5. Data model

| Table | Purpose |
|---|---|
| `shipments` | One row per NDR as read from the TMS (customer, address, reason, COD amount) |
| `conversations` | State machine: language, status, collected slots, pending proposal, outcome, flags, reminder/hand-off times, message and token counters |
| `messages` | Every agent / customer / ops message |
| `events` | Per-shipment timeline (PII-masked details) |
| `outbox` | Every TMS write with its Idempotency-Key, attempts and result |
| `rate_buckets` | Shared token bucket per TMS key (`tokens`, `updated_at`, `blocked_until` from Retry-After) |
| `opt_outs` | (phone hash, awb) pairs of customers who said STOP |
| `tenant_keys` | TMS keys seen (ours + graders'); other tables reference the hash |
| `notifications` | Messages sent to the customer's phone outside the chat (chat link, reminder): provider, masked number, text, status, schedule, attempts |
| `kv` | Small state: the NDR polling cursor, last poll/tick, chat link sent/opened |

New nullable columns are added to an existing database automatically at start-up (`db._add_missing_columns`), so upgrading doesn't need a reset.

## 6. Safety design

- **PII (legal: "no customer phone numbers or addresses in third-party AI logs"):**
  - The only third party that ever receives customer text is the **optional** Groq LLM. With no `GROQ_API_KEY`, nothing leaves our server.
  - Groq is called only for messages the rules could not understand. **Any message containing address details (house number, landmark, pincode) is never sent.**
  - Before sending, the text is masked: phones in any format (`+91`, spaces, dashes, dots), pincodes, house numbers, emails, self-introduced names ("my name is…", "मेरा नाम…"), plus everything we already know about that customer (name, phone, order address, address given in chat).
  - Groq returns only a label (intent, day, slot). Addresses always come from our own rules.
  - A logging filter applies the same masking to every log line; timeline details are masked; the console shows phones as `••••••1234`.
- **No promises:** the agent only sends template text. A second filter checks every outgoing message, agent and ops alike, for refund/discount/cashback/free-delivery offers in 4 languages; ops messages that match are rejected with HTTP 422.
- **Opt-out:** STOP variants in 4 languages → TMS `opt-out` + local record → one confirmation, then nothing (reminders included; ops messaging blocked). Production scope is the phone number. Via the grader hooks it is per shipment, because sandbox-generated NDRs share one placeholder phone.
- **No silent writes:** nothing reaches the TMS without the customer's "yes" to a summary that states the exact day, slot, address or action.

## 7. Deployment (Vercel)

| Concern | Choice |
|---|---|
| Compute | `api/index.py` → FastAPI as one Python function, `maxDuration` 300 s (a synchronous eval turn with TMS retries fits well inside) |
| Static UI | `frontend/dist` on the Vercel CDN; rewrites send `/api/*` to the function and everything else to `index.html` |
| State | Neon Postgres (`DATABASE_URL`); no in-memory state across requests except per-instance HTTP clients |
| Background work | No long-running process, so nothing runs unless `/api/cron/tick` is called. **Vercel Cron is configured but runs once a day** (free plan). **Every-minute operation requires an external scheduler** (cron-job.org), set up after deploy. The ops console sends due reminders (not polling) while it is open. The webhook is an optional fast path |
| Observability of the scheduler | Each tick and poll is recorded (time, trigger, result) and shown in the console header: *"Last TMS poll: 2m ago via scheduler"*, or *"scheduler off"* when nothing automatic called in 5 min. API: `GET /api/ops/status` |
| Realtime | Chat and console poll every 2.5–4 s (no websockets on serverless) |
| Secrets | Env vars only: `DATABASE_URL`, `TMS_API_KEY`, `GROQ_API_KEY`, `CRON_SECRET`, `OPS_TOKEN`, `EVAL_HOOKS_ENABLED`, `PUBLIC_BASE_URL` |

## 8. Testing strategy

| Layer | How |
|---|---|
| TMS client and executor | [backend/app/testing/fake_tms.py](../backend/app/testing/fake_tms.py) mimics the sandbox, including injected 500s, 429s, and "applied but response lost" (including lost replays). Tests assert exactly one booking per NDR |
| Agent | All 300 labelled samples replayed through the real orchestrator; graded on the TMS end state ([backend/app/evaluation.py](../backend/app/evaluation.py)); plus phrasings not in the samples ([test_agent_variants.py](../backend/tests/test_agent_variants.py)) |
| API contract | Grader hooks, ops takeover and metrics over HTTP ([test_api.py](../backend/tests/test_api.py)) |
| Live | [scripts/e2e_live.py](../scripts/e2e_live.py) runs 7 scenarios against the real TMS sandbox through the eval hooks, locally or against a deployment |

## 9. Reaching the customer

Every conversation has a private chat URL (`/chat/<uuid4 hex>`; the id is unguessable and acts as the access token). [backend/app/notify.py](../backend/app/notify.py) gets it to the customer without anyone on the desk:

| Step | What happens |
|---|---|
| Trigger | `services.start_for_ndr` (poller + TMS webhook) queues a `chat_link` notification right after the opener; `run_due_reminders` queues a `reminder` notification when the in-chat reminder fires. Grader-hook and demo chats get none |
| Rules | One row per (conversation, kind), enforced by a unique constraint, so polling again or a second reminder pass never re-sends. Skipped if the customer or number opted out, or the chat is closed. Quiet hours 21:00–09:00 IST: queued with `scheduled_for` = 09:00 |
| Delivery | `PROVIDERS[NOTIFY_PROVIDER]`. Demo: `simulated` (recorded, shown, not delivered). A real SMS gateway / WhatsApp template is one function. Exceptions → `failed`; `send_due` (every tick and console poll) sends queued messages after quiet hours and retries failures (max 5) |
| Tracking | Timeline events `chat_link_sent / _scheduled / _skipped / _send_failed`, `reminder_sent…`, then `chat_link_opened` on the customer's first visit. Console: auto-sent lines with the exact text, Link sent / Opened tags, Link opened % metric |
| Fallback | Ops can still send the same message from their own WhatsApp/SMS with one click (`wa.me` / `sms:` links), logged as `chat_link_shared` |
