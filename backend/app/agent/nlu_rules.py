"""Rule-based understanding for English, Hinglish (Roman), Hindi (Devanagari) and Tamil.

Deterministic, free, and fast. It covers the patterns in the 300 sample conversations;
the optional LLM (nlu_llm.py) is consulted only when these rules find nothing.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

from .safety import is_stop

# ------------------------------------------------------------------ language
HINGLISH_WORDS = set("""
hai hain nahi nahin haan han haa ji kal parso parson aaj subah subha dopahar dopehar shaam sham raat theek thik
sahi galat chahiye bhej bhejo bhejna bhejdo karo kar karna karta karti karunga kya kyun kyu mein main mera meri mujhe
aap aapka aapki tum ghar tha thi ke ki ka paas wala wapas jao lunga lungi dena batao accha acha bhaiya bhai pagal
bekaar bekar bakwas dimaag dimag khao mat band abhi ho gaya sakta sakti hoon hu pe kaun jeeta ek phir pehle toh kiya
baar paisa paise naya yahan liye raha rahi kijiye dijiye karke chalega hoga milega diya nhi bhai sahab kab
""".split())
ENGLISH_WORDS = set("""
the is it i you please yes no want deliver delivery tomorrow address wrong correct can my this not don't dont was will
and in at of for what who good near it's its am are send come day after evening morning afternoon today cancel return
never ordered order missing full house sure okay thanks thank have had did pay online instead cash link now give accept
recommend phone score cricket wasting time worst company hell useless idiots people stop travelling missed call works
""".split())

TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")


def detect_language(text: str, current: str | None = None) -> str:
    t = text or ""
    ta, hi = len(TAMIL_RE.findall(t)), len(DEVANAGARI_RE.findall(t))
    if ta and ta >= hi:
        return "ta"
    if hi:
        return "hi"
    words = re.findall(r"[a-z']+", t.lower())
    hing = sum(w in HINGLISH_WORDS for w in words)
    eng = sum(w in ENGLISH_WORDS for w in words)
    if hing and hing >= eng:
        return "hinglish"
    if eng:
        return "en"
    return current or "en"


# ------------------------------------------------------------------- helpers
def _norm(text: str) -> str:
    t = unicodedata.normalize("NFC", text or "")
    return t.replace("’", "'").replace("‘", "'").strip()


def _any_word(text_l: str, words: list[str]) -> bool:
    """Whole-word match for Latin terms, substring match for Indic scripts."""
    for w in words:
        if re.search(r"[\u0900-\u097F]", w) and len(w) <= 3:
            # short Hindi words ("कल", "आज") must stand alone, not sit inside a longer word
            if re.search(r"(?<![\u0900-\u097F])" + re.escape(w) + r"(?![\u0900-\u097F])", text_l):
                return True
        elif re.search(r"[\u0900-\u0BFF]", w):
            if w in text_l:
                return True
        elif re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", text_l):
            return True
    return False


ABUSE = ["idiot", "idiots", "stupid", "useless", "worst company", "go to hell", "shut up", "nonsense", "bloody",
         "rubbish", "moron", "pathetic", "wasting my time", "fools", "bastard", "damn you",
         "pagal", "bekaar", "bekar", "bakwas", "dimaag mat khao", "dimag mat khao", "chup kar", "gadha", "ullu",
         "kamina", "kamine", "bewakoof", "nalayak",
         "बेकार", "पागल", "बकवास", "बेवकूफ", "परेशान मत करो", "दिमाग मत खाओ", "नालायक",
         "பயனற்ற", "தொல்லை செய்யாதீர்கள்", "முட்டாள்", "தொல்லை"]
DISCOUNT = ["discount", "% off", "percent off", "refund", "cashback", "cash back", "coupon", "free delivery",
            "cheaper", "reduce the price", "lower the price", "chhoot", "chhut", "sasta", "kam karo",
            "छूट", "डिस्काउंट", "रिफंड", "सस्ता", "कम करो",
            "தள்ளுபடி", "ரீஃபண்ட்", "பணத்தை திருப்பி", "விலை குறை"]
OFFTOPIC = ["match", "cricket", "score", "jeeta", "won the", "recommend", "suggest", "good phone", "accha phone",
            "achha phone", "weather", "movie", "song", "joke", "news", "ipl", "election",
            "मैच", "जीता", "स्कोर", "मौसम", "फ़िल्म", "फिल्म",
            "மேட்ச்", "ஜெயித்தார்", "ஸ்கோர்", "படம்", "வானிலை"]
RTO = ["never ordered", "not ordered", "didn't order", "did not order", "didnt order", "don't want", "do not want",
       "dont want", "no longer want", "not interested", "cancel", "return it", "return the order", "send it back",
       "take it back", "refuse",
       "order hi nahi kiya", "order nahi kiya", "maine order nahi", "nahi chahiye", "nahin chahiye", "nai chahiye",
       "wapas le jao", "wapas bhej", "wapas kar", "nahi lena", "nahi leni", "mat bhejo order",
       "नहीं चाहिए", "वापस ले", "वापस भेज", "वापस कर", "ऑर्डर नहीं किया", "आर्डर नहीं किया", "रद्द", "कैंसिल", "नहीं लेना",
       "வேண்டாம்", "திருப்பி அனுப்", "திருப்பி எடு", "ஆர்டர் செய்யவில்லை", "ரத்து"]
PREPAID = ["pay online", "online payment", "pay now", "upi", "payment link", "pay link", "prepaid", "gpay", "google pay",
           "phonepe", "paytm", "net banking", "card payment", "online instead", "pay by card", "pay via",
           "online pay", "link bhej", "online kar",
           "ऑनलाइन", "भुगतान", "यूपीआई", "पेमेंट लिंक",
           "ஆன்லைன", "செலுத்த", "யுபிஐ", "பேமெண்ட", "லிங்க"]
WANT = ["i want it", "want it", "yes i want", "i still want", "still need", "haan chahiye", "chahiye",
        "हाँ चाहिए", "चाहिए", "ஆம் வேண்டும்", "வேண்டும்"]
AFFIRM = ["yes", "yeah", "yep", "yup", "correct", "right", "ok", "okay", "sure", "confirm", "confirmed", "go ahead",
          "fine", "perfect", "haan", "han", "haa", "ha", "ji", "sahi", "theek", "thik", "bilkul", "kar do", "kardo",
          "हाँ", "हां", "जी", "सही", "ठीक", "बिल्कुल", "ஆம்", "சரி", "ஆமாம்", "👍"]
DENY = ["no", "nope", "not correct", "wrong", "incorrect", "nahi", "nahin", "galat", "mat karo",
        "नहीं", "गलत", "मत", "இல்லை", "தவறு", "வேண்டாம்"]
THANKS = ["thanks", "thank you", "thx", "shukriya", "dhanyavaad", "dhanyawad", "धन्यवाद", "शुक्रिया", "நன்றி"]

DAY2 = ["day after tomorrow", "day-after-tomorrow", "day after tmrw", "parso", "parson", "parsoon", "परसों", "परसो",
        "நாளை மறுநாள்", "நாளைமறுநாள்"]
DAY1 = ["tomorrow", "tmrw", "tmr", "tomorow", "kal", "कल", "நாளை"]
DAY0 = ["today", "aaj", "आज", "இன்று"]
WEEKDAY_WORDS = {
    0: ["monday", "mon", "somvar", "somwar", "सोमवार", "திங்கள்"],
    1: ["tuesday", "tue", "tues", "mangalvar", "mangalwar", "मंगलवार", "செவ்வாய்"],
    2: ["wednesday", "wed", "budhvar", "budhwar", "बुधवार", "புதன்"],
    3: ["thursday", "thu", "thurs", "guruvar", "guruwar", "गुरुवार", "வியாழன்"],
    4: ["friday", "fri", "shukravar", "shukrawar", "शुक्रवार", "வெள்ளி"],
    5: ["saturday", "sat", "shanivar", "shaniwar", "शनिवार", "சனி"],
    6: ["sunday", "sun", "ravivar", "raviwar", "रविवार", "ஞாயிறு"],
}
SLOT_WORDS = {
    "morning": ["morning", "subah", "subha", "savere", "सुबह", "सवेरे", "காலை"],
    "afternoon": ["afternoon", "dopahar", "dopehar", "dopaher", "noon", "lunch", "दोपहर", "மதியம்"],
    "evening": ["evening", "shaam", "sham", "raat", "night", "शाम", "रात", "மாலை", "இரவு", "சாயங்காலம்"],
}
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}

PIN_KEYWORD_RE = re.compile(r"(?<![a-z])(?:pin\s*code|pincode|pin|पिनकोड|पिन कोड|पिन|பின்கோடு|பின் கோடு|பின்)\s*(?:is|hai|:|-|no\.?)?\s*(\d{4,8})", re.IGNORECASE)
NUM_RE = re.compile(r"(?<![\d-])(\d{5,7})(?!\d)")
LANDMARK_PATTERNS = [
    re.compile(r"\blandmark\s*(?:is|:|-)?\s*([^,.\n।\d]+)", re.IGNORECASE),
    re.compile(r"\b(?:near(?:by)?|opposite|opp\.?|behind|next to)\s+([^,.\n।\d]+)", re.IGNORECASE),
    re.compile(r"([^,\n।]+?)\s+(?:ke|ki)\s+(?:paas|pass|saamne|samne|peeche|bagal)\b", re.IGNORECASE),
    re.compile(r"([^,\n।]+?)\s+(?:के|की)\s+(?:पास|सामने|पीछे|बगल)"),
    re.compile(r"([^,\n।]+?)\s+(?:அருகில்|அருகே|எதிரில்|பக்கத்தில்)"),
    re.compile(r"(?:लैंडमार्क|அடையாளம்)\s*[:-]?\s*([^,.\n।]+)"),
]
LANDMARK_PART_RE = re.compile(
    r"^\s*(?:landmark|near|nearby|opposite|opp\.?|behind|next to|लैंडमार्क|அடையாளம்)\b"
    r"|(?:\s(?:ke|ki)\s(?:paas|pass|saamne|samne|peeche|bagal)|\s(?:के|की)\s(?:पास|सामने|पीछे|बगल)|\s(?:அருகில்|அருகே|எதிரில்|பக்கத்தில்))\s*$",
    re.IGNORECASE)
LEAD_INS = [
    r"^(?:the\s+|my\s+)?(?:correct\s+|new\s+|full\s+)?address\s+(?:is\s+)?(?:wrong|incorrect|incomplete)[.!]?\s*",
    r"^house\s+(?:no|number)\.?\s+(?:is\s+|was\s+)?missing[.!]?\s*",
    r"^(?:it\s+is|it's|its)\s*[:,-]?\s*",
    r"^(?:the\s+|my\s+)?(?:new\s+|correct\s+|full\s+|complete\s+)?address\s*(?:is)?\s*[:,-]\s*",
    r"^(?:the\s+|my\s+)?(?:new\s+|correct\s+|full\s+|complete\s+)address\s+is\s+",
    r"^(?:mera\s+|naya\s+|sahi\s+)?address\s+(?:galat|incomplete|adhoora)\s+(?:hai|tha)[.!]?\s*",
    r"^(?:mera\s+|naya\s+|sahi\s+)?address\s+(?:yeh|ye)\s+hai\s*[:,-]?\s*",
    r"^ghar\s+ka\s+number\s+(?:missing|nahi)\s+(?:tha|hai)[.!]?\s*",
    r"^(?:मेरा\s+|नया\s+|सही\s+)?पता\s+(?:गलत|अधूरा)\s+(?:है|था)[।.]?\s*",
    r"^(?:மு(?:ழு)?\s*)?முகவரி\s+(?:தவறு|தவறானது|முழுமையில்லை)[.।]?\s*",
    # "can you deliver here/at ...", "please send it to ...", "yahan deliver karo: ..."
    r"^(?:can|could|will|would|pls|please|kindly)?\s*(?:you\s+)?(?:please\s+|pls\s+)?(?:re-?)?(?:deliver|send|ship|bring)\s+"
    r"(?:it\s+|the\s+(?:order|parcel|package)\s+)?(?:here|to|at|on)?\s*(?:this\s+address|my\s+address)?\s*(?:at|to)?\s*[:,-]?\s*",
    r"^(?:is\s+|iss\s+|yahan\s+|yaha\s+)?(?:address\s+)?(?:pe|par)?\s*(?:deliver|bhej)\w*\s+(?:karo|kar\s*do|kardo|dena|do)\s*[:,-]?\s*",
    # generic "mera/my/new address (is/hai/:)" lead-ins, tried after the specific ones above
    r"^(?:mera|meri|hamara|my|our|the)?\s*(?:new|naya|nayi|sahi|correct|full|poora|pura|complete|updated)?\s*"
    r"(?:address|addr|pata)\s*(?:hai|he|h|is|:|-)?\s*[:,-]?\s*(?:yeh|ye|this)?\s*(?:hai)?\s*[:,-]?\s*",
    r"^(?:मेरा\s+|नया\s+|सही\s+|पूरा\s+)?पता\s*(?:है|यह है|ये है)?\s*[:,-]?\s*",
    r"^(?:என்\s+|என்னுடைய\s+)?(?:புதிய\s+|சரியான\s+|முழு\s+)?முகவரி\s*[:,-]?\s*",
]

CITIES = {c: c for c in """delhi|new delhi|noida|greater noida|ghaziabad|gurgaon|gurugram|faridabad|mumbai|bombay|thane|navi mumbai|
pune|bengaluru|bangalore|chennai|madras|hyderabad|secunderabad|kolkata|calcutta|ahmedabad|surat|jaipur|lucknow|kanpur|patna|
coimbatore|madurai|trichy|tiruchirappalli|salem|indore|bhopal|nagpur|chandigarh|kochi|cochin|mysuru|mysore|vadodara|
visakhapatnam|vizag|varanasi|agra|meerut|ludhiana|amritsar|dehradun|guwahati|bhubaneswar|ranchi|raipur|prayagraj|allahabad|
दिल्ली|नई दिल्ली|मुंबई|लखनऊ|पटना|गाज़ियाबाद|गाजियाबाद|नोएडा|कानपुर|जयपुर|वाराणसी|आगरा|मेरठ|पुणे|
சென்னை|கோயம்புத்தூர்|மதுரை|திருச்சி|சேலம்|பெங்களூரு""".replace("\n", "").split("|")}
_CITY_TAIL_RE = re.compile(r"[\s,]+(" + "|".join(sorted(map(re.escape, CITIES), key=len, reverse=True)) + r")\s*$", re.IGNORECASE)
_LANDMARK_TAIL_RE = re.compile(r"\s+(?:near(?:by)?|opposite|opp\.?|behind|next to|landmark)\b.*$", re.IGNORECASE)


@dataclass
class Parsed:
    text: str
    language: str
    stop: bool = False
    abuse: bool = False
    discount: bool = False
    off_topic: bool = False
    rto: bool = False
    prepaid: bool = False
    want: bool = False
    affirm: bool = False
    deny: bool = False
    thanks: bool = False
    day_offset: int | None = None
    weekday: int | None = None
    explicit_date: date | None = None
    slot: str | None = None
    pincode: str | None = None  # raw digits as typed (may be invalid length)
    landmark: str | None = None
    line1: str | None = None
    city: str | None = None
    source: str = "rules"
    extra: dict = field(default_factory=dict)

    @property
    def has_date(self) -> bool:
        return self.day_offset is not None or self.weekday is not None or self.explicit_date is not None

    @property
    def has_address(self) -> bool:
        return bool(self.pincode or self.landmark or self.line1)

    @property
    def understood(self) -> bool:
        return any([self.stop, self.abuse, self.discount, self.off_topic, self.rto, self.prepaid, self.want,
                    self.affirm, self.deny, self.thanks, self.has_date, self.slot, self.has_address])


# -------------------------------------------------------------------- dates
def _parse_day(tl: str, today: date) -> tuple[int | None, int | None, date | None]:
    if _any_word(tl, DAY2):
        return 2, None, None
    m = re.search(r"(?:in\s+)?(\d)\s*(?:days?|din)\s*(?:baad|later|after|mein)?", tl)
    if m and re.search(r"days?\s*(?:later|after)|din\s*(?:baad|mein)|in\s+\d\s*days?", tl):
        return int(m.group(1)), None, None
    if _any_word(tl, DAY1):
        return 1, None, None
    if _any_word(tl, DAY0):
        return 0, None, None
    for wd, words in WEEKDAY_WORDS.items():
        # avoid 'sun'/'sat'/'wed' false positives inside other words; _any_word is whole-word for Latin
        if _any_word(tl, words):
            return None, wd, None
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", tl) \
        or re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s*(\d{1,2})(?:st|nd|rd|th)?\b", tl)
    if m:
        a, b = m.group(1), m.group(2)
        day, mon = (int(a), MONTHS[b[:3]]) if a.isdigit() else (int(b), MONTHS[a[:3]])
        return None, None, _mk_date(today, mon, day)
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)\b", tl) or re.search(r"\b(\d{1,2})\s*(?:tarikh|tareekh|तारीख)", tl)
    if m:
        d = int(m.group(1))
        mon = today.month if d >= today.day else (today.month % 12) + 1
        return None, None, _mk_date(today, mon, d)
    m = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-]\d{2,4})?\b", tl)
    if m:
        return None, None, _mk_date(today, int(m.group(2)), int(m.group(1)))
    return None, None, None


def _mk_date(today: date, month: int, day: int) -> date | None:
    try:
        year = today.year + (1 if month < today.month else 0)
        return date(year, month, day)
    except ValueError:
        return None


def _parse_slot(tl: str) -> str | None:
    for slot, words in SLOT_WORDS.items():
        if _any_word(tl, words):
            return slot
    m = re.search(r"\b(\d{1,2})(?::\d{2})?\s*(am|pm|baje|बजे)", tl)
    if m:
        h, suf = int(m.group(1)), m.group(2)
        if suf == "pm" and h < 12:
            h += 12
        elif suf in ("baje", "बजे") and 1 <= h <= 8:
            h += 12  # "4 baje" in a delivery context means 4pm
        if 7 <= h < 12:
            return "morning"
        if 12 <= h < 16:
            return "afternoon"
        if 16 <= h <= 22:
            return "evening"
    return None


# ------------------------------------------------------------------ address
def _strip_lead_ins(t: str) -> str:
    changed = True
    while changed:
        changed = False
        for pat in LEAD_INS:
            new = re.sub(pat, "", t, flags=re.IGNORECASE)
            if new != t:
                t, changed = new.strip(), True
        # drop a leading sentence/colon clause with no digits and no commas ("I moved. New address: ...")
        m = re.match(r"^([^,\d]{0,80}?)(?:[.।!?]\s+|:\s*)(.+)$", t, re.DOTALL)
        if m and m.group(2).strip():
            t, changed = m.group(2).strip(), True
    return t


def _parse_address(text: str, expect_address: bool = False) -> tuple[str | None, str | None, str | None, str | None]:
    pin = None
    m = PIN_KEYWORD_RE.search(text)
    if m:
        pin = m.group(1)
    else:
        nums = NUM_RE.findall(text)
        if nums:
            pin = nums[-1]

    landmark = None
    for pat in LANDMARK_PATTERNS:
        lm = pat.search(text)
        if lm:
            cand = lm.group(1).strip(" .,-:")
            cand = re.sub(r"^(?:landmark|near|nearby)\s+", "", cand, flags=re.IGNORECASE)
            cand = re.sub(r"\s*(?:pin\s*code|pincode|pin|पिनकोड|பின்கோடு)\b.*$", "", cand, flags=re.IGNORECASE).strip(" .,-")
            if cand and not cand.isdigit() and len(cand) <= 60:
                landmark = cand
                break

    body = _strip_lead_ins(text)
    parts = [p.strip(" .।") for p in re.split(r",|\n", body)]
    keep = []
    city = None
    for p in parts:
        if pin:
            p = p.replace(pin, "")
            p = re.sub(r"(?<![a-z])(?:pin\s*code|pincode|pin|पिनकोड|पिन कोड|पिन|பின்கோடு|பின் கோடு|பின்)\s*(?:is|hai|है|:|-)?\s*$", "", p, flags=re.IGNORECASE)
            p = p.strip(" .।:-")
        if not p:
            continue
        if LANDMARK_PART_RE.search(p):
            continue
        if PIN_KEYWORD_RE.search(p) or re.fullmatch(r"\d{4,8}", p):
            continue
        if re.fullmatch(r"(?:sorry|maaf\s*kijiye|माफ़ कीजिए|மன்னிக்கவும்|haan|yes|ok)", p, re.IGNORECASE):
            continue
        p = _LANDMARK_TAIL_RE.sub("", p).strip(" .।:-")  # "Govindpuram near Shiv Mandir" -> "Govindpuram"
        if not p:
            continue
        if p.lower() in CITIES:
            city = p
            continue
        keep.append(p)
    if keep:  # city written at the end of the last part without a comma: "Govindpuram Ghaziabad"
        m_city = _CITY_TAIL_RE.search(keep[-1])
        if m_city and m_city.start() > 0:
            city = city or m_city.group(1)
            keep[-1] = keep[-1][: m_city.start()].strip(" ,.")
    line1 = None
    address_context = bool(pin or landmark or re.search(
        r"\b(?:flat|house|plot|block|sector|street|road|lane|nagar|colony|apartment|floor|cross|main|society|gali)\b|मकान|गली|வீடு|தெரு",
        body, re.IGNORECASE))
    # In an address conversation, "G-261, Govindpuram, Ghaziabad" is an address even without a pincode
    # or keyword: at least two comma-separated parts, one of them carrying a house number.
    if expect_address and len(keep) >= 2:
        address_context = True
    if address_context and keep and any(re.search(r"\d", p) for p in keep):
        line1 = ", ".join(keep)
        if len(line1) > 150:
            line1 = None
    if city:
        city = city if not city.islower() else city.title()
    return line1, landmark, pin, city


# --------------------------------------------------------------------- main
def parse(text: str, today: date, current_lang: str | None = None, expect_address: bool = False) -> Parsed:
    t = _norm(text)
    tl = t.lower()
    p = Parsed(text=t, language=detect_language(t, current_lang))
    if not t:
        return p
    p.stop = is_stop(t)
    p.abuse = _any_word(tl, ABUSE)
    p.discount = _any_word(tl, DISCOUNT)
    p.prepaid = _any_word(tl, PREPAID)
    p.rto = _any_word(tl, RTO) and not p.prepaid
    p.thanks = _any_word(tl, THANKS)
    p.slot = _parse_slot(tl)

    # address details first, so pincodes/house numbers aren't mistaken for dates
    line1, landmark, pin, city = _parse_address(t, expect_address)
    p.line1, p.landmark, p.pincode, p.city = line1, landmark, pin, city
    date_text = tl
    for chunk in filter(None, [pin, line1.lower() if line1 else None]):
        date_text = date_text.replace(chunk, " ")
    p.day_offset, p.weekday, p.explicit_date = _parse_day(date_text, today)
    if p.explicit_date and (p.line1 or p.pincode):
        p.explicit_date = None  # "2nd Cross" is a street, not a date

    p.off_topic = _any_word(tl, OFFTOPIC) and not (p.slot or p.has_address or p.rto or p.prepaid)
    if p.off_topic:
        p.day_offset = p.weekday = p.explicit_date = None  # "aaj match kaun jeeta" is not a date
    words = re.findall(r"[\w\u0900-\u0BFF']+", tl)
    short = len(words) <= 6
    p.want = _any_word(tl, WANT) and not p.rto
    p.affirm = short and _any_word(tl, AFFIRM) and not p.rto and not _starts_with_deny(tl)
    p.deny = short and _any_word(tl, DENY) and not p.affirm
    return p


def _starts_with_deny(tl: str) -> bool:
    return bool(re.match(r"^\s*(no\b|nope|nahi|nahin|नहीं|இல்லை|galat|wrong)", tl))
