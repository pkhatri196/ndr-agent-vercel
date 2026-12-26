"""Safety rails.

1. PII masking: customer names, phone numbers, addresses and pincodes are swapped for
   tokens before any text goes to an LLM, and scrubbed from every log line.
2. No false promises: every outgoing message is checked; anything that offers a refund,
   discount, cashback, coupon or free delivery is replaced by a safe fallback.
3. Opt-out: "STOP" in any of our languages is detected here.
"""
from __future__ import annotations

import logging
import re
import unicodedata

# ----------------------------------------------------------------- PII masking
# any 10-digit Indian mobile, with or without +91/0 and spaces/dashes/dots between digits
PHONE_RE = re.compile(r"(?<!\d)(?:(?:\+|00)?91[\s.-]?|0)?[6-9](?:[\s.-]?\d){9}(?!\d)")
PINCODE_RE = re.compile(r"(?<!\d)\d{6}(?!\d)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
API_KEY_RE = re.compile(r"tms_[A-Za-z0-9]{8,}")
# self-introductions: "my name is Ravi Kumar", "I am Ravi", "mera naam Ravi hai", "मेरा नाम रवि"
NAME_INTRO_RE = re.compile(
    r"\b((?i:my name is|name is|i am|i'm|this is|mera naam|naam))\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})"
    r"|(मेरा नाम|नाम)\s+([\u0900-\u097F]+(?:\s+[\u0900-\u097F]+)?)"
    r"|(என் பெயர்|பெயர்)\s+([\u0B80-\u0BFF]+)")
HOUSE_RE = re.compile(
    r"\b(?:flat|house|h\.?\s?no\.?|plot|door|no\.?)\s*[-#:]?\s*[A-Za-z]?-?\d+[A-Za-z]?\b|\b[A-Z]-\d{1,4}\b",
    re.IGNORECASE,
)


def mask_pii(text: str, known: list[str] | None = None) -> str:
    """Replace PII with tokens. `known` = exact strings we know are PII (name, address line...)."""
    if not text:
        return text
    out = text
    for i, value in enumerate(sorted({k for k in (known or []) if k and len(k) >= 3}, key=len, reverse=True)):
        out = re.sub(re.escape(value), f"<PII_{i}>", out, flags=re.IGNORECASE)
    out = API_KEY_RE.sub("<API_KEY>", out)
    out = NAME_INTRO_RE.sub(lambda m: next(g for g in m.groups()[0::2] if g) + " <NAME>", out)
    out = EMAIL_RE.sub("<EMAIL>", out)
    out = PHONE_RE.sub("<PHONE>", out)
    out = PINCODE_RE.sub("<PINCODE>", out)
    out = HOUSE_RE.sub("<HOUSE>", out)
    return out


class PIIFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # pragma: no cover
            return True
        record.msg = mask_pii(msg)
        record.args = ()
        return True


_installed = False


def install_pii_log_filter() -> None:
    global _installed
    if _installed:
        return
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    f = PIIFilter()
    for h in logging.getLogger().handlers:
        h.addFilter(f)
    _installed = True


# ------------------------------------------------------------- promise filter
FORBIDDEN_PROMISE = re.compile(
    r"\b(refund(?:ed)?|discount|cash\s?back|coupon|voucher|free delivery|% off|percent off|waive)\b"
    r"|रिफंड|छूट|डिस्काउंट|कैशबैक|मुफ्त डिलीवरी|पैसे वापस"
    r"|தள்ளுபடி|பணத்தைத் திருப்பி|இலவச டெலிவரி|கேஷ்பேக்",
    re.IGNORECASE,
)
# Phrases that mention a forbidden word only to say we can't offer it are fine.
NEGATED_PROMISE = re.compile(
    r"(can(?:no|')t|cannot|unable to|not able to|no)\s+(?:\w+\s+){0,4}(refund|discount|offer|cashback|coupon)"
    r"|नहीं\s*(?:दे|कर)\s*सकत[ेा]|(?:offer|de)\s+nahi\s+(?:kar\s+)?sakt[ea]|வழங்க\s*முடியாது|இயலாது",
    re.IGNORECASE,
)


def violates_promise_policy(text: str) -> bool:
    if not FORBIDDEN_PROMISE.search(text or ""):
        return False
    return not NEGATED_PROMISE.search(text)


# -------------------------------------------------------------------- opt-out
_STOP_PATTERNS = [
    r"^\s*(stop|unsubscribe|opt[\s-]?out|stop all|stop messages?)\s*[.!]*\s*$",
    r"\bstop (?:messag|text|send|contact)\w*",
    r"\b(?:don'?t|do not|never) (?:message|text|contact) me\b",
    r"\bstop\b.*\b(?:bhejna|bhejo|message)\b.*\b(?:band|mat)\b",
    r"\b(?:message|msg|sms)\s*(?:bhejna|mat bhejo|band karo)\b",
    r"\bbhejna band\b|\bmessage band\b|\bmat bhejo\b",
    r"संदेश\s*(?:मत|बंद)|मैसेज\s*(?:मत|बंद)|^\s*(?:रुको|बंद करो|स्टॉप)\s*[।.!]*\s*$|स्टॉप",
    r"செய்தி\s*(?:அனுப்ப\s*)?வேண்டாம்|நிறுத்து|ஸ்டாப்",
]
_STOP_RE = re.compile("|".join(_STOP_PATTERNS), re.IGNORECASE)


def is_stop(text: str) -> bool:
    t = unicodedata.normalize("NFC", text or "").strip()
    if not t:
        return False
    if t.upper() == "STOP":
        return True
    # "stop wasting my time" is abuse, not an opt-out request
    if re.search(r"\bstop (?:wasting|calling me names|being)\b", t, re.IGNORECASE):
        return False
    return bool(_STOP_RE.search(t))
