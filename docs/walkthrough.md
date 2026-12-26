# Walkthrough notes

## 1. Role-play: explaining a wrong reschedule to Ritu (ops head)

**Scenario (hypothetical).** A customer wrote "kal shaam" on Saturday at 11:50 pm. We don't deliver on Sundays, so the agent offered **Monday evening** and the customer replied "ok". The customer had actually meant Sunday and wasn't home on Monday. The courier made a wasted trip.

**What I'd say:**

> "Ritu, one of yesterday's re-attempts was wrong, and it was our fault, not the courier's. The customer wrote 'kal shaam' close to midnight. We don't deliver on Sundays, so the agent offered Monday evening, and the customer replied 'ok'. We wrote it to the TMS exactly once, so there was no double booking, but the customer expected Sunday and wasn't home.
>
> **Impact:** one wasted trip, no RTO yet. The shipment is back in the NDR queue and Fatima's team called the customer this morning; it's rebooked for today evening.
>
> **Why it happened:** the confirmation message said 'Mon, 28 Dec, evening'. That's correct, but a tired customer read 'ok' as 'tomorrow'. The agent did confirm; our confirmation just wasn't loud enough when we change the day the customer asked for.
>
> **What I'm changing (shipping this week):** (1) when we move a date (Sunday or out of window), require an explicit yes to the new day, not just 'ok'. Today the message already leads with 'we don't deliver on Sundays', but 'ok' is accepted. (2) Between 10 pm and 7 am, confirm with the weekday name *and* 'tomorrow / day after' so 'kal' near midnight can't be misread. (3) Every adjusted date is already logged as a `date_adjusted` timeline event; I'll add a console filter so the desk spot-checks 1 in 5 of those chats.
>
> **How you'll know it's fixed:** I'll send you the count of date-adjusted bookings and how many of them failed on re-attempt, daily, for the next two weeks."

Principles: own it, give the impact in numbers, say what was *not* affected (no double booking, thanks to idempotency), what's fixed, and how it will be measured. The per-shipment timeline (proposal → confirmation → TMS write) is how we find the root cause in minutes.

## 2. Scoping trade-offs I made

| Chose | Over | Why |
|---|---|---|
| Rule-based NLU + vetted templates, LLM as an optional classifier only | LLM-generated replies | Zero promise risk, correct Devanagari/Tamil, PII stays in-house, ₹0 LLM cost, deterministic tests. 300/300 on the samples. |
| Confirm-back before every write | One-shot writes | One extra message costs ~₹0.35; a wrong re-attempt costs a courier trip plus a likely RTO (₹150–200) |
| One re-attempt per NDR, then a human for changes | Letting the agent rebook | The TMS doesn't block double booking; couriers get penalised |
| Polling as the source of truth, webhook as a fast path | Webhook only | The TMS team said webhooks drop events |
| Web chat (WhatsApp-style) | Real WhatsApp | Meta Business verification and template approval take weeks; the agent is channel-agnostic |
| Vercel + Neon, polling UI | Long-running server + websockets | Free and fast to deploy; costs a shared DB rate limiter and an external cron |
| Out of scope: voice, refunds/disputes, order changes, >3-day slots | | Not in the brief's success metrics, or not allowed by brands |

## 3. What I'd measure in week 1 of a real rollout

**Leading (daily):**
- Time from NDR to first message (target < 30 min) and reply rate, by language and reason
- Rescued % of contacted, and outcome mix (re-attempt / address / prepaid / RTO / no reply)
- Outcome accuracy: the desk audits 50 random resolved chats a day (target ≥ 95%), plus every `date_adjusted` and `pincode_rejected` chat
- Takeover rate and *why* (not understood, abuse, re-schedule change, TMS rejection)
- Guardrails that must stay at **0**: duplicate re-attempts, messages after STOP, promises made, unmasked PII in logs
- TMS health: 5xx/429 rate, writes needing reconcile, writes still pending after 10 min
- Cost per rescued shipment (target ≤ ₹10; currently ~₹1.6 on message cost alone)

**Lagging (from day 3–7):**
- Re-attempt success rate (delivered on the booked slot), target > 70%
- RTO rate on pilot brands vs a holdout of non-pilot NDRs (31% → < 24%)
- Median time to resolve (target < 2 h)

**Rollout shape:** 2 brands and 10% of their NDRs on day 1, a holdout group for a fair RTO comparison, then expand once accuracy and the guardrails hold for 3 days.
