"""Shared provider-independent helpers for external farmer channels."""

from __future__ import annotations

import re
from html import escape
from typing import Any

from locations import DISTRICT_CENTERS


_CROP_PATTERNS = {
    "potato": (r"\b(?:potato|aloo|aalu)\b", "आलू"),
    "wheat": (r"\b(?:wheat|gehu|gehun)\b", "गेहूं", "गेहूँ"),
    "paddy": (r"\b(?:paddy|dhaan|dhan|rice)\b", "धान"),
    "mustard": (r"\b(?:mustard|sarson)\b", "सरसों"),
    "onion": (r"\b(?:onion|pyaaz|pyaz|pyaj)\b", "प्याज"),
    "sesamum": (r"\b(?:sesame|sesamum|til)\b", "तिल"),
}

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_HINDI_QUANTITY_WORDS = {
    "एक": 1, "ek": 1, "दो": 2, "do": 2, "तीन": 3, "teen": 3,
    "चार": 4, "char": 4, "chaar": 4, "पांच": 5, "पाँच": 5, "paanch": 5,
    "छह": 6, "cheh": 6, "छः": 6, "सात": 7, "saat": 7,
    "आठ": 8, "aath": 8, "नौ": 9, "nau": 9, "दस": 10, "das": 10,
    "ग्यारह": 11, "gyarah": 11, "बारह": 12, "barah": 12,
    "तेरह": 13, "terah": 13, "चौदह": 14, "chaudah": 14,
    "पंद्रह": 15, "pandrah": 15, "सोलह": 16, "solah": 16,
    "सत्रह": 17, "satrah": 17, "अठारह": 18, "atharah": 18,
    "उन्नीस": 19, "unnis": 19, "बीस": 20, "bees": 20,
}
_QUINTAL = r"(?:quintal|quintals?|qtl|क्विंटल)"
_DISTRICT_PATTERNS = {
    "Barabanki": (r"\bbarabanki\b", "बाराबंकी"), "Lucknow": (r"\blucknow\b", "लखनऊ"),
    "Kannauj": (r"\bkannauj\b", r"\bkannuj\b", "कन्नौज"), "Varanasi": (r"\bvaranasi\b", r"\bbanaras\b", "वाराणसी"),
    "Prayagraj": (r"\bprayagraj\b", r"\ballahabad\b", "प्रयागराज", "इलाहाबाद"),
}

# Codemix speech recognition generally returns a Latin transliteration of the
# district name. Use every district that has a routing anchor, not just the
# original pilot five.
for _district in DISTRICT_CENTERS:
    _DISTRICT_PATTERNS.setdefault(_district, (rf"\b{re.escape(_district.casefold())}\b",))


def extract_slots(text: str) -> dict[str, Any]:
    """Extract crop, quantity and district from Hindi, English, or codemix speech."""
    normalized = text.casefold().translate(_DEVANAGARI_DIGITS)
    result: dict[str, Any] = {}
    for crop, patterns in _CROP_PATTERNS.items():
        if any(re.search(pattern, normalized, re.IGNORECASE) for pattern in patterns):
            result["crop"] = crop
            break
    for district, patterns in _DISTRICT_PATTERNS.items():
        if any(re.search(pattern, normalized, re.IGNORECASE) for pattern in patterns):
            result["district"] = district
            break
    quantity = re.search(rf"\b(\d{{1,3}})\s*{_QUINTAL}\b", normalized, re.IGNORECASE)
    if quantity:
        value = int(quantity.group(1))
        if 1 <= value <= 200:
            result["qty_quintals"] = value
    else:
        words = "|".join(re.escape(word) for word in sorted(_HINDI_QUANTITY_WORDS, key=len, reverse=True))
        quantity_word = re.search(rf"(?<!\w)({words})\s*{_QUINTAL}(?!\w)", normalized, re.IGNORECASE)
        if quantity_word:
            result["qty_quintals"] = _HINDI_QUANTITY_WORDS[quantity_word.group(1)]
    return result


def missing_slots(slots: dict[str, Any]) -> list[str]:
    return [field for field in ("crop", "qty_quintals", "district") if not slots.get(field)]


def concise_hindi_reply(advisory: dict[str, Any]) -> str:
    """Safe spoken response with no invented quote, buyer or outcome."""
    slots = advisory["slots"]
    label = slots["crop_label"]
    recommendation = advisory["recommendation"]
    if recommendation["action"] == "data_unavailable":
        return (
            f"{label} के लिए चुनी हुई जगह के पास सत्यापित मंडी रिपोर्ट नहीं मिली। "
            "अभी बेचने या रोकने की सलाह नहीं दी जा रही है। नजदीकी मंडी से आज का भाव पूछकर फिर संपर्क करें।"
        )
    best = advisory.get("best_mandi")
    if best:
        return (
            f"{label} के लिए रिपोर्ट की तारीख {best['reported_at']} है। "
            f"{best['name']} का दर्ज भाव {best['modal_price_inr_per_quintal']} रुपये प्रति क्विंटल है। "
            "मंडी पहुंचने से पहले खरीदार से आज का भाव और खर्च पक्का करें।"
        )
    return f"{label} की सरकारी रिपोर्ट मिली है, लेकिन पूरा खर्च सत्यापित नहीं है। मंडी से आज का भाव और ढुलाई पक्की करें।"


def twiml_say(message: str, *, record_action: str | None = None) -> str:
    # Twilio's default `man` voice is English.  Pick a voice that explicitly
    # supports the Hindi locale so callers do not receive an English fallback.
    voice = 'Google.hi-IN-Standard-A'
    safe = escape(message)
    if record_action:
        action = escape(record_action, quote=True)
        return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?><Response>"
                f"<Say language=\"hi-IN\" voice=\"{voice}\">{safe}</Say>"
                f"<Record action=\"{action}\" method=\"POST\" maxLength=\"30\" timeout=\"5\" finishOnKey=\"#\" playBeep=\"true\" trim=\"trim-silence\"/>"
                "</Response>")
    return f"<?xml version=\"1.0\" encoding=\"UTF-8\"?><Response><Say language=\"hi-IN\" voice=\"{voice}\">{safe}</Say></Response>"
