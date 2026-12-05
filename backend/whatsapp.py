"""Meta WhatsApp Cloud API adapter for text and short voice-note replies."""

from __future__ import annotations

import json
import os
import ssl
import uuid
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import certifi


class WhatsAppUnavailable(RuntimeError):
    pass


GRAPH_VERSION = "v22.0"


def _settings() -> tuple[str, str]:
    token = os.getenv("META_WHATSAPP_ACCESS_TOKEN", "").strip()
    phone_id = os.getenv("META_WHATSAPP_PHONE_NUMBER_ID", "").strip()
    if not token or not phone_id:
        raise WhatsAppUnavailable("WhatsApp Cloud API is not configured")
    return token, phone_id


def whatsapp_status() -> dict[str, Any]:
    return {"configured": bool(os.getenv("META_WHATSAPP_ACCESS_TOKEN", "").strip() and os.getenv("META_WHATSAPP_PHONE_NUMBER_ID", "").strip()),
            "voice_notes": "enabled when the configured Meta app can receive and send audio media"}


def _json_request(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    token, _phone_id = _settings()
    request = Request(
        f"https://graph.facebook.com/{GRAPH_VERSION}{path}", data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST",
    )
    try:
        with urlopen(request, timeout=20, context=ssl.create_default_context(cafile=certifi.where())) as response:
            body = json.loads(response.read().decode())
    except HTTPError as exc:
        # Keep provider diagnostics useful without logging access tokens, request bodies, or phone numbers.
        summary = f"HTTP {exc.code}"
        try:
            error_body = json.loads(exc.read().decode())
            error = error_body.get("error", {}) if isinstance(error_body, dict) else {}
            if isinstance(error, dict):
                code = error.get("code")
                subcode = error.get("error_subcode")
                if isinstance(code, int):
                    summary += f"; Meta code {code}"
                if isinstance(subcode, int):
                    summary += f"; subcode {subcode}"
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
        raise WhatsAppUnavailable(f"WhatsApp API request failed ({summary})") from None
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise WhatsAppUnavailable(f"WhatsApp API request failed ({type(exc).__name__})") from None
    if not isinstance(body, dict) or body.get("error"):
        raise WhatsAppUnavailable("WhatsApp API rejected the request")
    return body


def send_text(recipient: str, text: str) -> None:
    _token, phone_id = _settings()
    _json_request(f"/{phone_id}/messages", {"messaging_product": "whatsapp", "to": recipient, "type": "text", "text": {"body": text[:4096]}})


def download_media(media_id: str) -> tuple[bytes, str]:
    token, _phone_id = _settings()
    metadata_request = Request(f"https://graph.facebook.com/{GRAPH_VERSION}/{media_id}", headers={"Authorization": f"Bearer {token}"})
    try:
        with urlopen(metadata_request, timeout=15, context=ssl.create_default_context(cafile=certifi.where())) as response:
            metadata = json.loads(response.read().decode())
        media_url = metadata.get("url") if isinstance(metadata, dict) else None
        mime_type = metadata.get("mime_type", "audio/ogg") if isinstance(metadata, dict) else "audio/ogg"
        if not isinstance(media_url, str) or not media_url.startswith("https://"):
            raise ValueError("missing media URL")
        media_request = Request(media_url, headers={"Authorization": f"Bearer {token}"})
        with urlopen(media_request, timeout=25, context=ssl.create_default_context(cafile=certifi.where())) as response:
            data = response.read(8_000_001)
    except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        raise WhatsAppUnavailable(f"WhatsApp media download failed ({type(exc).__name__})") from None
    if not data or len(data) > 8_000_000:
        raise WhatsAppUnavailable("WhatsApp media is empty or too large for short transcription")
    return data, mime_type


def incoming_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    """Return a message identity plus only the data needed to prepare its reply."""
    output: list[dict[str, str]] = []
    for entry in payload.get("entry", []) if isinstance(payload, dict) else []:
        for change in entry.get("changes", []) if isinstance(entry, dict) else []:
            value = change.get("value", {}) if isinstance(change, dict) else {}
            for message in value.get("messages", []) if isinstance(value, dict) else []:
                kind = message.get("type")
                sender = message.get("from")
                message_id = message.get("id")
                if not isinstance(sender, str) or not isinstance(message_id, str) or kind not in {"text", "audio"}:
                    continue
                if kind == "text" and isinstance(message.get("text", {}).get("body"), str):
                    output.append({"id": message_id, "from": sender, "type": "text", "content": message["text"]["body"]})
                elif kind == "audio" and isinstance(message.get("audio", {}).get("id"), str):
                    output.append({"id": message_id, "from": sender, "type": "audio", "content": message["audio"]["id"]})
    return output
