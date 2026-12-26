"""Optional LLM fallback (Groq free tier) for messages the rules could not understand.

Guarantees:
  * PII is masked before the text leaves our server (names, phones, pincodes, house numbers).
  * The LLM only CLASSIFIES (intent + day + slot). It never writes customer-facing text
    and never triggers a TMS write directly: the state machine still asks for a "yes".
  * Any error / timeout -> we fall back to the rules result. The agent works with no key at all.

Enable by setting GROQ_API_KEY (see .env.example). Model: GROQ_MODEL (default llama-3.1-8b-instant).
"""
from __future__ import annotations

import json
from datetime import date

import httpx

from ..config import settings
from ..util import get_logger
from .nlu_rules import Parsed
from .safety import mask_pii

log = get_logger("llm")

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
INTENTS = {"reschedule", "address", "prepaid", "cancel_return", "stop", "abusive", "discount_request",
           "off_topic", "yes", "no", "want_delivery", "thanks", "unclear"}

SYSTEM = """You classify ONE customer chat message for an Indian courier's failed-delivery assistant.
Messages may be English, Hinglish (Hindi in Roman script), Hindi (Devanagari) or Tamil.
Return ONLY a JSON object with keys:
  intent: one of reschedule|address|prepaid|cancel_return|stop|abusive|discount_request|off_topic|yes|no|want_delivery|thanks|unclear
  day_offset: integer days from today (0=today,1=tomorrow,2=day after) or null
  weekday: 0-6 (Mon=0) if a weekday is named, else null
  slot: morning|afternoon|evening or null
  language: en|hinglish|hi|ta
Rules: "stop" only if they ask to stop messages. Asking for refund/discount/free delivery = discount_request.
Not ordered / don't want / return it = cancel_return. Wanting to pay by UPI/online/link = prepaid."""


def llm_parse(text: str, rules: Parsed, conv, today: date, known_pii: list[str] | None = None) -> Parsed | None:
    if not settings.llm_active:
        return None
    if rules.line1 or rules.landmark or rules.pincode:
        return None  # anything address-like is handled by the rules and never sent out
    masked = mask_pii(text, known=known_pii)
    context = f"Failure reason: {conv.reason_code}. Today is {today.strftime('%A')}."
    try:
        resp = httpx.post(
            GROQ_URL,
            headers={"Authorization": f"Bearer {settings.groq_api_key}"},
            json={
                "model": settings.groq_model,
                "temperature": 0,
                "max_tokens": 120,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": SYSTEM},
                             {"role": "user", "content": f"{context}\nMessage: {masked}"}],
            },
            timeout=8,
        )
        resp.raise_for_status()
        body = resp.json()
        conv.llm_tokens = (conv.llm_tokens or 0) + int(body.get("usage", {}).get("total_tokens", 0))
        data = json.loads(body["choices"][0]["message"]["content"])
    except Exception as e:  # network, quota, bad JSON: rules result stands
        log.warning("llm fallback unavailable: %s", type(e).__name__)
        return None

    intent = data.get("intent") if data.get("intent") in INTENTS else "unclear"
    p = Parsed(text=rules.text, language=data.get("language") if data.get("language") in {"en", "hinglish", "hi", "ta"} else rules.language,
               source="llm")
    p.stop = intent == "stop"
    p.abuse = intent == "abusive"
    p.discount = intent == "discount_request"
    p.off_topic = intent == "off_topic"
    p.rto = intent == "cancel_return"
    p.prepaid = intent == "prepaid"
    p.want = intent == "want_delivery"
    p.affirm = intent == "yes"
    p.deny = intent == "no"
    p.thanks = intent == "thanks"
    if intent in {"reschedule", "want_delivery", "yes"}:
        if isinstance(data.get("day_offset"), int) and 0 <= data["day_offset"] <= 7:
            p.day_offset = data["day_offset"]
        elif isinstance(data.get("weekday"), int) and 0 <= data["weekday"] <= 6:
            p.weekday = data["weekday"]
        if data.get("slot") in {"morning", "afternoon", "evening"}:
            p.slot = data["slot"]
    # addresses are never sent unmasked, so address details always come from the rules
    p.line1, p.landmark, p.pincode, p.city = rules.line1, rules.landmark, rules.pincode, rules.city
    return p
