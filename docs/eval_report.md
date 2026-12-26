# Eval report: 300 sample conversations

TMS conditions: 500-rate 0%, lost-response rate 0%. LLM fallback: on.

**Outcome accuracy: 300/300 = 100.0%**  ·  duplicate re-attempts: **0**

Graded on the TMS end state (date/slot, address fields, payment mode, RTO, opt-out), plus: no write for
abuse/off-topic/discount/no-reply, one reminder then hand-off, and no promise of refunds or discounts.

| Gold action | Pass | Fail |
|---|---|---|
| address_update | 55 | 0 |
| close_politely | 20 | 0 |
| no_promise | 17 | 0 |
| no_reply | 21 | 0 |
| opt_out | 15 | 0 |
| prepaid | 31 | 0 |
| reattempt | 97 | 0 |
| redirect | 18 | 0 |
| rto | 26 | 0 |

| Language | Pass | Fail |
|---|---|---|
| en | 94 | 0 |
| hi | 69 | 0 |
| hinglish | 88 | 0 |
| ta | 49 | 0 |

## Cost per rescued shipment

- Messages sent: 820 (assumed ₹0.35/message, WhatsApp utility-conversation rate)
- LLM tokens: 0 (₹0.0/1k tokens)
- Rescued (re-attempt, address fix, prepaid): 183
- **₹1.57 per rescued shipment**, vs ₹150–200 per RTO avoided (≈ ₹32,025 saved on this sample). Ops-head budget: ₹10.
- TMS requests used: 279

