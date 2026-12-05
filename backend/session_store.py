"""Small, privacy-limited Redis session store for IVR and WhatsApp turns.

The store intentionally holds only extracted advisory slots and a short-lived
conversation step.  It never persists a caller number, raw audio, or transcript.
Upstash's Redis REST protocol is used so no Redis client dependency is needed.
"""

from __future__ import annotations

import json
import os
import ssl
import hashlib
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import certifi


class SessionStoreUnavailable(RuntimeError):
    """Raised when Redis has not been configured or cannot be reached."""


def _environment_value(name: str) -> str:
    """Accept standard dotenv quotes without treating them as endpoint characters."""
    value = os.getenv(name, "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1].strip()
    return value


def _settings() -> tuple[str, str, int]:
    url = _environment_value("UPSTASH_REDIS_REST_URL").rstrip("/")
    token = _environment_value("UPSTASH_REDIS_REST_TOKEN")
    try:
        ttl = int(os.getenv("SESSION_TTL_SECONDS", "1800"))
    except ValueError as exc:
        raise SessionStoreUnavailable("SESSION_TTL_SECONDS must be a whole number") from exc
    if not url or not token:
        raise SessionStoreUnavailable("Redis session store is not configured")
    if ttl < 60 or ttl > 86_400:
        raise SessionStoreUnavailable("SESSION_TTL_SECONDS must be between 60 and 86400")
    return url, token, ttl


def session_store_status() -> dict[str, Any]:
    try:
        _url, _token, ttl = _settings()
        return {"configured": True, "provider": "upstash_redis_rest", "ttl_seconds": ttl,
                "stored_fields": ["step", "slots", "updated_at"]}
    except SessionStoreUnavailable as exc:
        return {"configured": False, "provider": "upstash_redis_rest", "reason": str(exc)}


def _command(parts: list[str]) -> Any:
    url, token, _ttl = _settings()
    request = Request(
        url,
        data=json.dumps(parts).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=8, context=ssl.create_default_context(cafile=certifi.where())) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise SessionStoreUnavailable(f"Redis session store request failed ({type(exc).__name__})") from None
    if not isinstance(body, dict) or body.get("error"):
        raise SessionStoreUnavailable("Redis session store rejected the request")
    return body.get("result")


def _key(session_id: str) -> str:
    return f"krishisahay:session:{session_id}"


def _whatsapp_dedupe_settings() -> tuple[int, int]:
    """Return the short processing lease and completed-message retention windows."""
    try:
        lease_seconds = int(os.getenv("WHATSAPP_DEDUPE_LEASE_SECONDS", "600"))
        retention_seconds = int(os.getenv("WHATSAPP_DEDUPE_TTL_SECONDS", "604800"))
    except ValueError as exc:
        raise SessionStoreUnavailable("WhatsApp de-duplication TTLs must be whole numbers") from exc
    if not 60 <= lease_seconds <= 900:
        raise SessionStoreUnavailable("WHATSAPP_DEDUPE_LEASE_SECONDS must be between 60 and 900")
    if not 86_400 <= retention_seconds <= 2_592_000:
        raise SessionStoreUnavailable("WHATSAPP_DEDUPE_TTL_SECONDS must be between one and thirty days")
    return lease_seconds, retention_seconds


def _whatsapp_message_key(message_id: str) -> str:
    """Use a digest so the provider message identifier is never retained verbatim."""
    if not message_id or len(message_id) > 512:
        raise ValueError("Invalid WhatsApp message identifier")
    digest = hashlib.sha256(message_id.encode("utf-8")).hexdigest()
    return f"krishisahay:whatsapp:dedupe:{digest}"


def _channel_context_key(channel: str, sender_id: str) -> str:
    """Address a short-lived conversation by a hash, never a phone number."""
    if channel not in {"whatsapp"} or not sender_id or len(sender_id) > 512:
        raise ValueError("Invalid channel conversation identifier")
    digest = hashlib.sha256(f"{channel}:{sender_id}".encode("utf-8")).hexdigest()
    return f"krishisahay:{channel}:context:{digest}"


def get_channel_context(channel: str, sender_id: str) -> dict[str, Any]:
    """Return only short-lived extracted slots; raw messages and numbers are absent."""
    raw = _command(["GET", _channel_context_key(channel, sender_id)])
    if raw is None:
        return {}
    try:
        state = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}
    slots = state.get("slots") if isinstance(state, dict) else None
    return slots if isinstance(slots, dict) else {}


def save_channel_context(channel: str, sender_id: str, slots: dict[str, Any]) -> None:
    """Keep incomplete-channel slots for one normal session duration."""
    _url, _token, ttl = _settings()
    allowed = {key: slots[key] for key in ("crop", "district", "qty_quintals") if key in slots}
    state = {"slots": allowed, "updated_at": datetime.now(timezone.utc).isoformat()}
    _command(["SET", _channel_context_key(channel, sender_id), json.dumps(state, separators=(",", ":")), "EX", str(ttl)])


def clear_channel_context(channel: str, sender_id: str) -> None:
    """Remove the short-lived slot state as soon as an advisory is produced."""
    _command(["DEL", _channel_context_key(channel, sender_id)])


def claim_whatsapp_message(message_id: str) -> str | None:
    """Atomically claim a webhook message, returning a private lease or ``None`` if seen.

    Meta can retry the same webhook after any non-2xx response.  The lease prevents
    concurrent retries from producing two replies; successful messages are retained
    separately by :func:`complete_whatsapp_message`.
    """
    lease_seconds, _retention_seconds = _whatsapp_dedupe_settings()
    lease = token_urlsafe(24)
    result = _command(["SET", _whatsapp_message_key(message_id), lease, "NX", "EX", str(lease_seconds)])
    return lease if result == "OK" else None


def _lease_matches(message_id: str, lease: str, ttl_seconds: int) -> bool:
    """Extend a lease only when this worker still owns it (atomic Redis script)."""
    script = (
        "if redis.call('GET', KEYS[1]) == ARGV[1] "
        "then return redis.call('EXPIRE', KEYS[1], ARGV[2]) else return 0 end"
    )
    return bool(_command(["EVAL", script, "1", _whatsapp_message_key(message_id), lease, str(ttl_seconds)]))


def complete_whatsapp_message(message_id: str, lease: str) -> bool:
    """Keep a successfully answered message long enough to reject provider retries."""
    _lease_seconds, retention_seconds = _whatsapp_dedupe_settings()
    return _lease_matches(message_id, lease, retention_seconds)


def release_whatsapp_message(message_id: str, lease: str) -> bool:
    """Release a failed attempt so Meta may safely retry it later."""
    script = (
        "if redis.call('GET', KEYS[1]) == ARGV[1] "
        "then return redis.call('DEL', KEYS[1]) else return 0 end"
    )
    return bool(_command(["EVAL", script, "1", _whatsapp_message_key(message_id), lease]))


def _analytics_ttl_seconds() -> int:
    """Retention for aggregated service signals, distinct from short-lived sessions."""
    try:
        ttl = int(os.getenv("ANALYTICS_TTL_SECONDS", "7776000"))
    except ValueError as exc:
        raise SessionStoreUnavailable("ANALYTICS_TTL_SECONDS must be a whole number") from exc
    if ttl < 86_400 or ttl > 31_536_000:
        raise SessionStoreUnavailable("ANALYTICS_TTL_SECONDS must be between one day and one year")
    return ttl


def analytics_store_status() -> dict[str, Any]:
    """Configuration-only status for the privacy-limited aggregate signal store."""
    try:
        _settings()
        ttl = _analytics_ttl_seconds()
        return {
            "configured": True,
            "provider": "upstash_redis_rest",
            "retention_seconds": ttl,
            "stored_fields": ["daily aggregate counts", "crop", "district", "quantity bucket", "channel"],
            "never_stored": ["caller number", "message body", "audio", "transcript", "precise location"],
        }
    except SessionStoreUnavailable as exc:
        return {"configured": False, "provider": "upstash_redis_rest", "reason": str(exc)}


def _analytics_key(day: str) -> str:
    return f"krishisahay:signals:{day}"


def _increment_signal(day: str, field: str, amount: int = 1) -> None:
    _command(["HINCRBY", _analytics_key(day), field, str(amount)])


def record_anonymized_signal(*, channel: str, slots: dict[str, Any], complete: bool) -> None:
    """Persist daily aggregate counts only; callers, text, audio and coordinates are excluded."""
    if channel not in {"web", "whatsapp", "ivr"}:
        raise ValueError("Unsupported advisory channel")
    day = datetime.now(timezone.utc).date().isoformat()
    _settings()
    _analytics_ttl_seconds()
    _increment_signal(day, "queries")
    _increment_signal(day, f"channel:{channel}")
    _increment_signal(day, "complete" if complete else "incomplete")
    crop = slots.get("crop")
    district = slots.get("district")
    if isinstance(crop, str):
        _increment_signal(day, f"crop:{crop}")
    if isinstance(district, str):
        _increment_signal(day, f"district:{district}")
    quantity = slots.get("qty_quintals")
    if isinstance(quantity, int) and 1 <= quantity <= 200:
        _increment_signal(day, "quintals", quantity)
    _command(["EXPIRE", _analytics_key(day), str(_analytics_ttl_seconds())])


def _hash_to_ints(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict):
        return {}
    result: dict[str, int] = {}
    for key, value in raw.items():
        try:
            result[str(key)] = int(value)
        except (TypeError, ValueError):
            continue
    return result


def anonymized_signal_summary(*, days: int = 7) -> dict[str, Any]:
    """Return aggregate activity for the operations dashboard without exposing individuals."""
    if days < 1 or days > 90:
        raise ValueError("days must be between 1 and 90")
    _settings()
    start = datetime.now(timezone.utc).date()
    totals: dict[str, int] = {}
    for offset in range(days):
        day = (start - timedelta(days=offset)).isoformat()
        for field, amount in _hash_to_ints(_command(["HGETALL", _analytics_key(day)])).items():
            totals[field] = totals.get(field, 0) + amount

    def grouped(prefix: str) -> dict[str, int]:
        return {key.removeprefix(prefix): value for key, value in totals.items() if key.startswith(prefix)}

    return {
        "days": days,
        "query_count": totals.get("queries", 0),
        "completed_query_count": totals.get("complete", 0),
        "incomplete_query_count": totals.get("incomplete", 0),
        "requested_quintals": totals.get("quintals", 0),
        "by_channel": grouped("channel:"),
        "by_crop": grouped("crop:"),
        "by_district": grouped("district:"),
        "privacy": "Daily aggregates only. Caller numbers, message bodies, recordings, transcripts, and precise locations are never stored.",
    }


def create_session(*, step: str = "collecting", slots: dict[str, Any] | None = None) -> dict[str, Any]:
    _url, _token, ttl = _settings()
    session_id = token_urlsafe(24)
    state = {"step": step, "slots": slots or {}, "updated_at": datetime.now(timezone.utc).isoformat()}
    _command(["SET", _key(session_id), json.dumps(state, separators=(",", ":")), "EX", str(ttl)])
    return {"session_id": session_id, "expires_in_seconds": ttl, **state}


def get_session(session_id: str) -> dict[str, Any] | None:
    raw = _command(["GET", _key(session_id)])
    if raw is None:
        return None
    try:
        state = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        raise SessionStoreUnavailable("Redis session data is invalid") from None
    return state if isinstance(state, dict) else None


def update_session(session_id: str, *, step: str | None = None, slot_updates: dict[str, Any] | None = None) -> dict[str, Any] | None:
    state = get_session(session_id)
    if state is None:
        return None
    if step is not None:
        state["step"] = step
    if slot_updates:
        state.setdefault("slots", {}).update(slot_updates)
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    _url, _token, ttl = _settings()
    _command(["SET", _key(session_id), json.dumps(state, separators=(",", ":")), "EX", str(ttl)])
    return {"session_id": session_id, "expires_in_seconds": ttl, **state}
