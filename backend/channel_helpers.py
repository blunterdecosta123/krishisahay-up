"""Shared provider-independent helpers for external farmer channels."""

from __future__ import annotations

import difflib
import re
from html import escape
from typing import Any

from voice_lexicon import CROP_ALIASES, DISTRICT_ALIASES, HINDI_NUMBER_ALIASES

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
    "ninety": 90, "hundred": 100,
}


def _normalize(text: str) -> str:
    """Create a language-neutral matching surface after speech has been translated."""
    return re.sub(r"[^a-z0-9]+", " ", text.casefold().translate(_DEVANAGARI_DIGITS)).strip()


def _spoken_number(words: list[str]) -> int | None:
    """Read a normalized English number phrase from Sarvam's translate mode."""
    value = 0
    current = 0
    for word in words:
        number = _NUMBER_WORDS.get(word)
        if number is None:
            return None
        if number == 100:
            current = max(1, current) * 100
        else:
            current += number
    value += current
    return value if 1 <= value <= 200 else None


def _quantity_value(text: str, normalized: str, *, have_crop: bool, have_district: bool) -> int | None:
    with_unit = re.search(r"\b(\d{1,3})\s*(?:quintal|quintals?|qtl)\b", normalized)
    if with_unit and 1 <= int(with_unit.group(1)) <= 200:
        return int(with_unit.group(1))

    digit_values = [int(value) for value in re.findall(r"\b(\d{1,3})\b", normalized) if 1 <= int(value) <= 200]
    # Translation sometimes drops the unit. Do not guess unless crop and district
    # are already unambiguous and there is exactly one plausible quantity.
    if have_crop and have_district and len(set(digit_values)) == 1:
        return digit_values[0]

    # WhatsApp text and some telephony transcripts can remain in Hindi or
    # Roman-Hindi despite translation mode. Support the complete 1–100 Hindi
    # cardinal vocabulary without requiring the word "quintal" to survive.
    raw = text.casefold().translate(_DEVANAGARI_DIGITS)
    matches: list[int] = []
    for word, value in HINDI_NUMBER_ALIASES.items():
        # Python's ``\w`` does not treat every Devanagari combining mark as a
        # word character, so use whitespace boundaries to avoid matching the
        # ``तीस`` inside ``सैंतीस``.
        if re.search(rf"(?<!\S){re.escape(word.casefold())}(?!\S)", raw):
            matches.append(value)
    if have_crop and have_district and len(set(matches)) == 1:
        return matches[0]

    words = normalized.split()
    for start in range(len(words)):
        for end in range(start + 1, min(len(words), start + 3) + 1):
            value = _spoken_number(words[start:end])
            if value is not None and ("quintal" in words[end:end + 2] or (have_crop and have_district)):
                return value
    return None


def _option_value(transcript: str, options: list[dict[str, str]], aliases: dict[str, tuple[str, ...]]) -> str | None:
    """Match an exact official option, with a cautious typo-tolerant fallback.

    The option list is supplied by Agmarknet at request time, so no crop or
    district vocabulary is baked into the call flow.
    """
    normalized = _normalize(transcript)
    raw = transcript.casefold()
    candidates: list[tuple[str, str]] = []
    for option in options:
        key = option.get("key")
        label = option.get("label")
        if not isinstance(key, str) or not key:
            continue
        names = {key, label}
        if isinstance(label, str):
            names.update(aliases.get(label, ()))
        if isinstance(key, str):
            names.update(aliases.get(key, ()))
        for name in names:
            # Native-script aliases need their own matching pass because the
            # English normalizer intentionally strips non-Latin characters.
            if isinstance(name, str) and name and any(ord(char) > 127 for char in name):
                if name.casefold() in raw:
                    return key
            if isinstance(name, str) and _normalize(name):
                candidates.append((_normalize(name), key))
    exact = [candidate for candidate in candidates if re.search(rf"(?<![a-z0-9]){re.escape(candidate[0])}(?![a-z0-9])", normalized)]
    if exact:
        return max(exact, key=lambda candidate: len(candidate[0]))[1]

    words = normalized.split()
    ranked: list[tuple[float, str]] = []
    for candidate, key in candidates:
        width = len(candidate.split())
        for start in range(max(0, len(words) - width + 1)):
            phrase = " ".join(words[start:start + width])
            similarity = difflib.SequenceMatcher(None, phrase, candidate).ratio()
            # Translation can use a common synonym (for example "sesame" for
            # Agmarknet's "Sesamum"), so accept a close match only when it is
            # still unambiguous under the margin check below.
            if similarity >= 0.76:
                ranked.append((similarity, key))
    ranked.sort(reverse=True)
    if not ranked:
        return None
    best_score, best_key = ranked[0]
    # Never guess when two different official options are similarly likely.
    if len(ranked) > 1 and ranked[1][1] != best_key and best_score - ranked[1][0] < 0.06:
        return None
    return best_key


def extract_slots(
    text: str, *, crops: list[dict[str, str]], districts: list[dict[str, str]], known_slots: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract bilingual fields against the current official Agmarknet options."""
    normalized = _normalize(text)
    result: dict[str, Any] = {}
    crop = _option_value(text, crops, CROP_ALIASES)
    district = _option_value(text, districts, DISTRICT_ALIASES)
    if crop:
        result["crop"] = crop
    if district:
        result["district"] = district
    known_slots = known_slots or {}
    quantity = _quantity_value(
        text, normalized,
        have_crop=bool(crop or known_slots.get("crop")),
        have_district=bool(district or known_slots.get("district")),
    )
    if quantity is not None:
        result["qty_quintals"] = quantity
    return result


def missing_slots(slots: dict[str, Any]) -> list[str]:
    return [field for field in ("crop", "qty_quintals", "district") if not slots.get(field)]


def hindi_sell_hold_line(timing: dict[str, Any]) -> str:
    """Give IVR and WhatsApp the identical, evidence-labelled timing line."""
    action = timing.get("action")
    if action == "consider_wait":
        days = timing.get("best_after_days")
        confidence = "कम-विश्वास वाले " if timing.get("confidence") == "low" else ""
        return (
            f"रोकने का संकेत: अगले {days} दिन में बेहतर भाव का {confidence}अनुमान है। "
            f"अगर फसल सुरक्षित रख सकते हैं, तो {days} दिन बाद आज का खरीदार भाव फिर जांचकर बेचने पर विचार करें। "
            "यह पक्का भाव नहीं है।"
        )
    if action == "storage_required":
        return (
            "रोकने का संभावित संकेत है, लेकिन भंडारण की पुष्टि नहीं है। "
            "बिना सुरक्षित भंडारण के केवल इस अनुमान के आधार पर फसल न रोकें; आज का खरीदार भाव और खर्च जांचें।"
        )
    if action == "no_supported_reason_to_wait":
        confidence = "कम-विश्वास वाले " if timing.get("confidence") == "low" else ""
        return (
            f"आज बेचने का संकेत: {confidence}अनुमान में अगले 3 दिन में आज से बेहतर भाव नहीं दिखता। "
            "इसलिए केवल बेहतर भाव के लिए फसल रोकने की जरूरत नहीं है; मंडी पहुंचने से पहले खरीदार से आज का भाव पक्का करें।"
        )
    return (
        "बेचने या रोकने का कोई पुष्ट संकेत उपलब्ध नहीं है, क्योंकि पूर्वानुमान के लिए पर्याप्त सत्यापित डेटा नहीं मिला। "
        "आज का खरीदार भाव और खर्च जांचकर ही निर्णय लें।"
    )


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
    # A transport rate card may be intentionally unconfigured. In that case a
    # routed official price is still safe to speak, but it is not a net quote.
    quoted = best or next(iter(advisory.get("ranked_mandis") or []), None)
    timing = advisory.get("selling_timing") or {}
    if quoted:
        response = (
            f"{label} के लिए रिपोर्ट की तारीख {quoted['reported_at']} है। "
            f"{quoted['name']} का दर्ज भाव {quoted['modal_price_inr_per_quintal']} रुपये प्रति क्विंटल है। "
        )
        if timing.get("action") == "consider_wait":
            response += (
                f"दर्ज आधिकारिक इतिहास के मॉडल में {timing['best_after_days']} दिन बाद लगभग "
                f"{timing['forecast_price_inr_per_quintal']} रुपये प्रति क्विंटल का संभावित स्तर दिख रहा है, "
                f"जो हाल के औसत से {timing['expected_change_pct']} प्रतिशत अधिक है। "
                + hindi_sell_hold_line(timing)
            )
        else:
            response += hindi_sell_hold_line(timing)
        return response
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
