# Dellivery NDR Rescue Agent

An AI agent that reaches cash-on-delivery customers after a failed delivery (NDR), in **English, Hinglish, Hindi (Devanagari) or Tamil (Tamil script)**. It fixes what can be fixed (new slot, corrected address with a pincode check, switch to prepaid, or a confirmed return) and writes the outcome back to the TMS **idempotently**. An ops console shows every conversation, lets the desk take over any chat, and reports rescue metrics.

- **Discovery note:** [docs/discovery.md](docs/discovery.md)
- **Architecture:** [docs/architecture.md](docs/architecture.md): components, conversation lifecycle, idempotent write-back, data model, safety, deployment
- **Eval report (300 sample conversations):** [docs/eval_report.md](docs/eval_report.md): **300/300 outcomes correct**, 0 duplicate re-attempts, **₹1.57 per rescued shipment**
- **Walkthrough notes** (wrong-reschedule role-play, trade-offs, week-1 metrics): [docs/walkthrough.md](docs/walkthrough.md)
- **How customers are reached:** every new NDR automatically gets a message with a link to its chat (and one reminder), in the customer's language, respecting STOP and quiet hours. See [Reaching the customer](#reaching-the-customer-chat-link-sent-automatically)
- **TMS behaviour as probed:** [docs/tms-api-notes.md](docs/tms-api-notes.md)

## Architecture

```
TMS ──webhook ndr.created──▶ /api/webhooks/tms ─┐    (fast path; the TMS drops webhooks)
scheduler* ─────────────▶ /api/cron/tick ──────┼─▶ poll NDRs (paginated, cursor in DB) ─▶ Postgres
                                                 │      shipments · conversations · messages · events · outbox · rate_buckets
               Orchestrator (state machine, runs inside each request)
                 ├─ NLU: rules for 4 languages  (+ optional Groq LLM fallback, PII-masked, classify-only)
                 ├─ Validators: IST date window (today..+3, no Sunday), slot, pincode via /v1/pincodes, brand rules
                 ├─ Replies: vetted templates per language/script  → no free-text promises, ever
                 └─ Executor: outbox + deterministic Idempotency-Key + retries + reconcile ─▶ TMS write-back
Channels: WhatsApp-style web chat (polling), reached via a chat link sent automatically (notify.py) · grader test hooks (sync HTTP)
Ops console: live list + filters · conversation + per-shipment timeline · takeover · metrics
```

\* *Scheduler:* Vercel Cron (built in, **once a day** on the free plan) and/or an external every-minute job you set up (cron-job.org). See [What runs automatically](#what-runs-automatically).

**Key principle:** the LLM never decides and never writes. Code validates every slot, repeats the outcome back to the customer, and writes to the TMS only after an explicit "yes".

### How the hard requirements are met

| Requirement | Where | How |
|---|---|---|
| **M2** retries + backoff | [backend/app/tms/client.py](backend/app/tms/client.py) | 5xx/timeouts → exponential backoff with jitter, bounded by a time budget; 4xx never retried |
| **M2** rate limiting | [backend/app/tms/ratelimit.py](backend/app/tms/ratelimit.py) | Token bucket per API key (28/min). Kept in Postgres so all serverless instances share it; `429` → honour `Retry-After` |
| **M2** pagination | `TMSClient.iter_ndr`, `services.poll_ndrs` | Follows `next_page` until null; the poller walks a few pages per tick with a DB cursor to stay under the limit |
| **M2/M4** idempotent write-back | [backend/app/actions/executor.py](backend/app/actions/executor.py) | Key = `sha256(tenant, ndr_id, action, payload)`, saved in `outbox` **before** the call and reused on every retry. If retries run out, read the shipment back to check whether the write landed. One confirmed re-attempt per NDR, ever. (Probed: the TMS dedupes only on the key; a new key books a second re-attempt.) |
| **M3** right opener per reason | [backend/app/agent/templates.py](backend/app/agent/templates.py) | 5 reason-specific openers × 4 languages |
| **M3** language | [backend/app/agent/nlu_rules.py](backend/app/agent/nlu_rules.py) | Script detection + Hinglish word list + NDR `preferred_language`; follows the customer if they switch |
| **M3** structured outcome + confirm | [backend/app/agent/orchestrator.py](backend/app/agent/orchestrator.py) | `reattempt{date,slot}`, `address{line1,landmark,city,pincode}`, `prepaid`, `rto`, `opt_out`; always repeated back for a yes/no |
| **M3** one reminder | `Agent.maybe_remind` | One reminder after `REMINDER_MINUTES` of silence, then handed to ops |
| **M3** refusal / abuse | orchestrator | Firm "not ordered / don't want" → confirm → RTO; abuse → polite close, no write, flagged for ops |
| **M4** timeline | `events` table, console "Timeline" tab | Every message, proposal, confirmation, TMS attempt/success/rejection/reconcile, takeover |
| **M5** console | [frontend/src/Ops.tsx](frontend/src/Ops.tsx) | Filters (status, reason, language, brand, needs-human, search), conversation, timeline, TMS writes + live TMS shipment, takeover/hand-back, metrics |
| **M6** PII masking | [backend/app/agent/safety.py](backend/app/agent/safety.py) | Phones, pincodes, house numbers, names and API keys masked in every log line and before any LLM call; phones shown masked in the console |
| **M6** no promises | templates + `violates_promise_policy` | Replies come only from vetted templates; outgoing filter (agent and ops) blocks refund/discount/cashback/free-delivery offers in all 4 languages |
| **M6** STOP | `is_stop`, `Agent._opt_out` | STOP / "message band karo" / "मैसेज मत भेजो" / "செய்தி வேண்டாம்"… → `POST /opt-out`, one confirmation, then silence (reminders included) |
| **G1** eval + ₹/rescue | [backend/app/evaluation.py](backend/app/evaluation.py), [eval/run_eval.py](eval/run_eval.py) | Replays all 300 samples through the real agent against a fake TMS (optionally flaky) and grades the TMS end state |
| **G2** brand config | [backend/app/brands.yaml](backend/app/brands.yaml) | Tone, allowed actions, languages per brand |
| **Bonus** | | Pincode serviceability check before every address write; replies in Hindi and Tamil script |

## Grader test hooks

Enabled with `EVAL_HOOKS_ENABLED=1`. The contract is exactly as specified:

```
POST /api/eval/conversations                 {"awb", "tms_api_key"}  -> {"conversation_id", "messages": [{"text"}]}
POST /api/eval/conversations/{id}/messages   {"text"}                -> {"messages": [{"text"}]}
```

The second call returns only after the write-back has finished. If the TMS loses the response to a successful write, the same `Idempotency-Key` is retried, then the shipment is read back to confirm. A grader re-sending the same message cannot double-book.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp .env.example .env            # fill TMS_API_KEY (and optionally GROQ_API_KEY)
cd frontend && npm install && npm run build && cd ..
cd backend && ../.venv/bin/uvicorn app.main:app --reload --port 8000
# open http://localhost:8000      (home: demo chat)   http://localhost:8000/ops   (console)
```

For frontend hot reload, run `npm run dev` in `frontend/` (it proxies `/api` to :8000).

### Tests and eval

```bash
.venv/bin/python -m pytest                        # 62 tests: TMS client under failure, agent, API contract, safety
.venv/bin/python eval/run_eval.py                 # 300 samples -> docs/eval_report.md
.venv/bin/python eval/run_eval.py --fail 0.2 --lost 0.3   # same, against a flaky TMS
.venv/bin/python scripts/e2e_live.py              # 7 scenarios against the REAL TMS sandbox via the eval hooks
.venv/bin/python scripts/e2e_live.py --base-url https://<your-app>.vercel.app   # same, against a deployment
```

## Configuration

All settings are environment variables, read in [backend/app/config.py](backend/app/config.py). Locally they come from `.env`; on Vercel, from Project → Settings → Environment Variables.

| Variable | Required | Purpose |
|---|---|---|
| `DATABASE_URL` | **Yes on Vercel** | Postgres connection string (Neon). Empty locally → SQLite file `ndr.db` |
| `GROQ_API_KEY` | No | Turns on the LLM fallback for messages the rules don't understand |
| `TMS_API_KEY` | For demo/poller | Your sandbox tenant key (`POST /v1/sandbox/tenants`) |
| `EVAL_HOOKS_ENABLED` | For grading | `1` enables `/api/eval/*` |
| `CRON_SECRET` | Recommended | Protects `/api/cron/tick` (send `Authorization: Bearer <secret>` or `?secret=`) |
| `OPS_TOKEN` | Optional | Protects `/api/ops/*`; enter it in the console header |
| `PUBLIC_BASE_URL` | No | e.g. `https://<app>.vercel.app`. Used in customer chat links (default: the address the console is opened on) |
| `NOTIFY_PROVIDER` | No | `simulated` (default) sends the chat link + reminder automatically through a simulated provider; `off` disables it |
| `QUIET_HOURS_START`, `QUIET_HOURS_END` | No | No messages to customers between these IST hours (default 21 → 9) |
| `REMINDER_MINUTES`, `HANDOFF_MINUTES` | No | Reminder after N min of silence; hand to ops M min later |

## Deploy to Vercel

1. Push this repo to GitHub and import it in Vercel. `vercel.json` already sets the build (React), the Python function `api/index.py` (maxDuration 300 s) and the rewrites.
2. Storage → add **Neon Postgres** from the Marketplace. It sets `DATABASE_URL` automatically.
3. Add env vars: `TMS_API_KEY`, `EVAL_HOOKS_ENABLED=1`, `CRON_SECRET`, optionally `GROQ_API_KEY`, `OPS_TOKEN`.
4. Deploy, then check `https://<app>.vercel.app/api/health` (it should report `"db": "postgresql"`).
5. **Required for near-real-time operation:** create a free job on cron-job.org that calls `GET https://<app>.vercel.app/api/cron/tick?secret=<CRON_SECRET>` **every minute**. Without it, polling and reminders run only once a day (see below).
6. Optional: register the webhook fast path once, with `POST /v1/webhooks {"url": "https://<app>.vercel.app/api/webhooks/tms"}`.
7. Open the ops console. The badge at the top must say **"Last TMS poll: … via scheduler"** and must **not** say "scheduler off".

## Reaching the customer: chat link, sent automatically

The agent lives in a WhatsApp-style web chat. Each conversation has its own private link (`/chat/<random id>`). **Nobody on the desk has to start anything:**

1. The poller (or the TMS webhook) finds a new NDR and opens a conversation.
2. The customer is sent **one short message with the link**, in their language: *"Hi Asha, Dellivery here. We couldn't deliver your Plum order (AWB…) today. Pick a new time or fix the address in 1 minute: https://…/chat/…"*
3. They tap it and land in the chat with the agent's first message waiting. The agent takes it from there to the TMS write.
4. If they stay silent for `REMINDER_MINUTES`, **one reminder** goes to their phone the same way.

Rules: never to a customer who said STOP; at most one link and one reminder per conversation; **no messages 9 PM–9 AM IST** (queued and sent in the morning); a failed send is retried on the next tick. Conversations started through the grader hooks or the home-page demo get no message (the customer is already in the chat).

**What ops sees:** each conversation shows *"✓ Chat link sent automatically to ••••••1234 · 2m ago"* (click to read the exact text), then **"Customer opened the link"**; the list shows **Link sent / Opened** tags, and the metrics show **Link opened %**. **Open link as customer ↗** opens exactly what the customer sees. If a message can't be delivered, ops can still send it from their own WhatsApp/SMS with one click ("Send it yourself instead").

**Delivery provider (`NOTIFY_PROVIDER`):** the demo runs with `simulated`: every message is created, timed, rate-limited by the rules above and shown in the console, but not handed to a real SMS/WhatsApp network, because that needs a paid or business-verified account (an Indian SMS gateway with DLT registration, or a Meta-approved WhatsApp template). Plugging one in is a single function in [backend/app/notify.py](backend/app/notify.py) (`PROVIDERS`) plus one setting. `off` disables automatic sending.

> Locally the link points to `http://localhost:8000`, which only opens on your own computer. On Vercel it is the deployment's public `https://` address (or `PUBLIC_BASE_URL` if set).

## What runs automatically

There is no always-on server on Vercel, so nothing runs in the background unless something calls `/api/cron/tick`. Each call polls one page of open NDRs (opening up to `SYNC_MAX_NEW_PER_TICK` = 5 new chats), sends due reminders, and retries pending TMS writes.

| Trigger | Set up by | Frequency | Notes |
|---|---|---|---|
| Vercel Cron ([vercel.json](vercel.json), `0 3 * * *`) | Automatic on deploy | **Once a day** (free-plan limit) | A backstop only, not enough for the 30-minute contact target |
| External scheduler (cron-job.org) → `/api/cron/tick` | **You, after deploying** | Every minute | Needed for the 30-minute target and on-time reminders |
| TMS webhook `ndr.created` | You, one-time registration | Instant | Fast path; the TMS team says it drops events, so it never replaces polling |
| "Poll TMS now" button in the console | Ops, by hand | On click | Also the only trigger when running locally |
| Ops console open in a browser | — | Every 4 s | Sends due **reminders** only (no TMS polling) |

The console header shows **when the TMS was last polled, by what (button / scheduler / Vercel cron), and whether it worked**. "Scheduler off" means no automatic call in the last 5 minutes. The same data is at `GET /api/ops/status`.

The grader test hooks don't depend on any of this: they start each conversation directly.

## Trade-offs and known limits

- **Rules first, LLM optional.** Deterministic, free (₹0 LLM cost), testable, and PII never leaves the server. The cost is that unusual phrasings fall back to a clarifying question (and Groq, if a key is set); after 3 misses the chat goes to a human.
- **Templates, not generated text.** Guarantees correct script and no promises. It reads a little formal.
- **Polling chat, not websockets.** Serverless-friendly; 2–3 s latency in the UI.
- **Opt-out scope.** Production channels block by phone number (never message that customer again). Through the grader hooks it is per shipment, because the sandbox gives every generated NDR the same placeholder phone, and a phone-level block would silence unrelated test shipments.
- **No always-on worker.** On Vercel, polling and reminders depend on an external every-minute scheduler; without it they run once a day (shown in the console as "scheduler off").
- **Address issue → address update only.** The courier re-attempts automatically with the new address; we don't also book a slot unless the customer asks.
- **Re-schedules after a confirmed booking go to a human** rather than booking a second re-attempt (couriers are penalised for double booking).
- **Message delivery is simulated in the demo.** The chat link and reminder are sent automatically by the system, but through the `simulated` provider: real SMS/WhatsApp delivery needs a paid or business-verified provider (DLT-registered SMS gateway, or a Meta-approved WhatsApp template). Everything else (timing, quiet hours, STOP, retries, tracking) is real.
- **Not built:** voice calls; a native WhatsApp conversation (customers chat in the web page instead).
