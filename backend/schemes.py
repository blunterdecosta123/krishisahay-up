"""Read-only retrieval of publicly published Uttar Pradesh agriculture schemes.

The endpoint is intentionally a source directory, not an eligibility engine:
government portals can change without notice and the app has no farmer identity,
landholding, category, or application data with which to decide eligibility.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import threading
import time
from typing import Any
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

import certifi
import ssl


OFFICIAL_PORTAL = "https://agridarshan.up.gov.in/"
DEFAULT_API_BASE = "https://agridarshan.up.gov.in/api/"
PUBLIC_FEEDS = ("farmerRegister/schemesWorkPlans", "farmerRegister/schemesGuidelines")
_TLS = ssl.create_default_context(cafile=certifi.where())
_cache_lock = threading.Lock()
_cache: dict[str, Any] = {"expires_at": 0.0, "payload": None}


def _api_base() -> str:
    candidate = os.getenv("UP_SCHEME_API_BASE", DEFAULT_API_BASE).strip() or DEFAULT_API_BASE
    parsed = urlparse(candidate)
    if parsed.scheme != "https" or parsed.hostname not in {"agridarshan.up.gov.in", "agriculture.up.gov.in"}:
        return DEFAULT_API_BASE
    return candidate.rstrip("/") + "/"


def _ttl_seconds() -> int:
    try:
        return max(300, min(int(os.getenv("SCHEME_CACHE_TTL_SECONDS", "21600")), 86_400))
    except ValueError:
        return 21_600


def _fetch_json(path: str) -> Any:
    request = Request(
        urljoin(_api_base(), path),
        headers={"Accept": "application/json", "User-Agent": "KrishiSahay-UP/1.0 (+official-source-directory)"},
    )
    with urlopen(request, timeout=8, context=_TLS) as response:
        body = response.read(1_500_000)
    return json.loads(body.decode("utf-8"))


def _records(payload: Any) -> list[dict[str, Any]]:
    """Find the public list in a portal response without relying on one schema."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("data", "result", "results", "content", "items", "records"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            nested = _records(value)
            if nested:
                return nested
    return []


def _text(item: dict[str, Any], names: tuple[str, ...]) -> str:
    for name in names:
        value = item.get(name)
        if value not in (None, ""):
            return " ".join(str(value).split())
    return ""


def _normalise_record(item: dict[str, Any]) -> dict[str, str] | None:
    title = _text(item, ("schemesInEng", "schemeName", "departmentalSchemeName", "title", "name", "heading", "workPlanName", "schemesInHindi"))
    if not title or len(title) > 400:
        return None
    summary = _text(item, ("description", "details", "schemeDescription", "content", "remarks", "guideline", "subProgramInEng", "subProgramInHindi"))[:900]
    if not summary:
        year = _text(item, ("financialYear",))
        dates = " – ".join(filter(None, (_text(item, ("startDate",)), _text(item, ("endDate",)))))
        summary = " · ".join(filter(None, (year, dates)))
    link = _text(item, ("url", "link", "documentUrl", "filePath", "fileUrl", "attachment"))
    if link:
        link = urljoin(OFFICIAL_PORTAL, link)
        parsed = urlparse(link)
        if parsed.scheme != "https" or parsed.hostname not in {"agridarshan.up.gov.in", "agriculture.up.gov.in"}:
            link = ""
    return {"title": title, "summary": summary, "url": link or OFFICIAL_PORTAL}


def _load_live_schemes() -> dict[str, Any]:
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get("payload")
        if cached and now < float(_cache["expires_at"]):
            return {**cached, "cache": "fresh"}
    records: list[dict[str, str]] = []
    failures: list[str] = []
    for feed in PUBLIC_FEEDS:
        try:
            records.extend(filter(None, (_normalise_record(item) for item in _records(_fetch_json(feed)))))
        except Exception as exc:
            failures.append(type(exc).__name__)
    unique: dict[tuple[str, str], dict[str, str]] = {}
    for record in records:
        unique[(record["title"].casefold(), record["url"])] = record
    payload: dict[str, Any] = {
        "available": bool(unique),
        "source": "Uttar Pradesh Agriculture Department",
        "source_url": OFFICIAL_PORTAL,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "schemes": list(unique.values())[:40],
        "notice": "Official listing only. Confirm eligibility, application dates, district allocation, and funding on the source portal before acting.",
        "unavailable_reason": None if unique else "The official public scheme feed did not return a readable listing right now.",
    }
    if failures and not unique:
        payload["unavailable_reason"] = "The official scheme service could not be reached right now. Try the official portal directly."
    with _cache_lock:
        _cache["payload"] = payload
        _cache["expires_at"] = time.monotonic() + _ttl_seconds()
    return {**payload, "cache": "live"}


def official_schemes(*, crop: str | None = None, district: str | None = None) -> dict[str, Any]:
    """Return live official entries, with relevance only as a display aid."""
    result = _load_live_schemes()
    crop_term = (crop or "").casefold().replace("-", " ").strip()
    # Do not hide statewide schemes just because their title does not name a crop.
    entries = result.get("schemes", [])
    matching = [
        item for item in entries
        if crop_term and crop_term in f"{item['title']} {item['summary']}".casefold()
    ]
    selected = (matching or entries)[:8]
    return {
        **result,
        "schemes": selected,
        "crop_filter": crop or None,
        "district_context": district or None,
        "crop_matched": bool(matching),
    }
