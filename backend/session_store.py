"""Small, privacy-limited Redis session store for IVR and WhatsApp turns.

The store intentionally holds only extracted advisory slots and a short-lived
conversation step.  It never persists a caller number, raw audio, or transcript.
Upstash's Redis REST protocol is used so no Redis client dependency is needed.
"""

from __future__ import annotations

import json
import os
import ssl
from datetime import datetime, timezone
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
