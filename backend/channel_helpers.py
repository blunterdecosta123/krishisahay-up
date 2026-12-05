"""Shared provider-independent helpers for external farmer channels."""

from __future__ import annotations

import difflib
import re
from html import escape
from typing import Any


def _normalize(text: str) -> str:
    """Create a language-neutral matching surface after speech has been translated."""
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def _option_value(transcript: str, options: list[dict[str, str]]) -> str | None:
    """Match an exact official option, with a cautious typo-tolerant fallback.

    The option list is supplied by Agmarknet at request time, so no crop or
    district vocabulary is baked into the call flow.
    """
    normalized = _normalize(transcript)
    candidates: list[tuple[str, str]] = []
    for option in options:
        key = option.get("key")
        label = option.get("label")
        if not isinstance(key, str) or not key:
            continue
        for name in {key, label}:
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


def extract_slots(text: str, *, crops: list[dict[str, str]], districts: list[dict[str, str]]) -> dict[str, Any]:
    """Extract fields from Sarvam's English translation using live official options."""
    normalized = _normalize(text)
    result: dict[str, Any] = {}
    crop = _option_value(normalized, crops)
    district = _option_value(normalized, districts)
    if crop:
        result["crop"] = crop
    if district:
        result["district"] = district
    quantity = re.search(r"\b(\d{1,3})\s*(?:quintal|quintals?|qtl)\b", normalized)
    if quantity and 1 <= int(quantity.group(1)) <= 200:
        result["qty_quintals"] = int(quantity.group(1))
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
