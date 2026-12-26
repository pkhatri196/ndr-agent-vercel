"""Run the eval harness on the 300 labelled sample conversations and write docs/eval_report.md.

  python eval/run_eval.py                       # clean TMS
  python eval/run_eval.py --fail 0.2 --lost 0.3 # flaky TMS: random 500s + lost write responses
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data" / "pack" / "sample_conversations.jsonl"))
    ap.add_argument("--fail", type=float, default=0.0, help="TMS 500 rate")
    ap.add_argument("--lost", type=float, default=0.0, help="rate of successful writes whose response is lost")
    ap.add_argument("--out", default=str(ROOT / "docs" / "eval_report.md"))
    args = ap.parse_args()

    os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(tempfile.mkdtemp()) / "eval.db")
    sys.path.insert(0, str(ROOT / "backend"))
    import logging

    logging.disable(logging.WARNING)
    from app.config import settings
    from app.evaluation import run_offline

    r = run_offline(args.data, fail_rate=args.fail, lost_rate=args.lost)
    lines = [
        "# Eval report: 300 sample conversations",
        "",
        f"TMS conditions: 500-rate {args.fail:.0%}, lost-response rate {args.lost:.0%}. "
        f"LLM fallback: {'on' if settings.llm_active else 'off (rules only)'}.",
        "",
        f"**Outcome accuracy: {r['passed']}/{r['total']} = {r['accuracy']:.1%}**  ·  duplicate re-attempts: **{r['duplicate_reattempts']}**",
        "",
        "Graded on the TMS end state (date/slot, address fields, payment mode, RTO, opt-out), plus: no write for",
        "abuse/off-topic/discount/no-reply, one reminder then hand-off, and no promise of refunds or discounts.",
        "",
        "| Gold action | Pass | Fail |", "|---|---|---|",
        *[f"| {k} | {v.get('ok', 0)} | {v.get('fail', 0)} |" for k, v in sorted(r["by_action"].items())],
        "",
        "| Language | Pass | Fail |", "|---|---|---|",
        *[f"| {k} | {v.get('ok', 0)} | {v.get('fail', 0)} |" for k, v in sorted(r["by_language"].items())],
        "",
        "## Cost per rescued shipment",
        "",
        f"- Messages sent: {r['messages_out']} (assumed ₹{settings.cost_per_message_inr}/message, WhatsApp utility-conversation rate)",
        f"- LLM tokens: {r['llm_tokens']} (₹{settings.llm_cost_per_1k_tokens_inr}/1k tokens)",
        f"- Rescued (re-attempt, address fix, prepaid): {r['rescued']}",
        f"- **₹{r['cost_per_rescued_inr']} per rescued shipment**, vs ₹150–200 per RTO avoided "
        f"(≈ ₹{r['rto_cost_avoided_inr']:,.0f} saved on this sample). Ops-head budget: ₹10.",
        f"- TMS requests used: {r['tms_requests']}",
        "",
    ]
    if r["failures"]:
        lines += ["## Failures", ""]
        for f in r["failures"]:
            lines.append(f"- {f['id']} ({f['language']}, {f['action']}): {f['detail']}")
    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(json.dumps({k: r[k] for k in ("accuracy", "duplicate_reattempts", "cost_per_rescued_inr")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
