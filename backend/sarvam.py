"""Server-side Sarvam REST adapters used by browser, IVR and WhatsApp flows."""

from __future__ import annotations

import base64
import json
import os
import ssl
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import certifi


class SpeechProviderUnavailable(RuntimeError):
    pass


def _key() -> str:
    value = os.getenv("SARVAM_API_KEY", "").strip()
    if not value:
        raise SpeechProviderUnavailable("Sarvam speech service is not configured")
    return value


def _post_json(path: str, payload: dict) -> dict:
    request = Request(
        f"https://api.sarvam.ai{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"api-subscription-key": _key(), "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=30, context=ssl.create_default_context(cafile=certifi.where())) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise SpeechProviderUnavailable(f"Sarvam speech request failed ({type(exc).__name__})") from None
    if not isinstance(body, dict):
        raise SpeechProviderUnavailable("Sarvam returned an invalid response")
    return body


def synthesize(text: str, *, language_code: str = "hi-IN") -> tuple[bytes, str]:
    if not text.strip() or len(text) > 2500:
        raise ValueError("Text must be between 1 and 2500 characters")
    body = _post_json("/text-to-speech", {
        "text": text.strip(), "language_code": language_code,
        "model": "bulbul:v4-flash", "speaker": os.getenv("SARVAM_TTS_SPEAKER", "simran_en_customer"),
        "speech_sample_rate": 22050, "output_audio_codec": "wav",
    })
    audios = body.get("audios")
    if not isinstance(audios, list) or not audios or not isinstance(audios[0], str):
        raise SpeechProviderUnavailable("Sarvam did not return audio")
    try:
        return base64.b64decode(audios[0], validate=True), "audio/wav"
    except ValueError:
        raise SpeechProviderUnavailable("Sarvam returned invalid audio") from None


def transcribe_audio(audio: bytes, *, filename: str = "voice.wav", content_type: str = "audio/wav") -> str:
    """Transcribe a short provider-fetched audio clip without retaining it."""
    if not audio or len(audio) > 8_000_000:
        raise ValueError("Audio must be non-empty and at most 8 MB")
    boundary = f"----KrishiSahay{uuid.uuid4().hex}"
    fields = {
        "model": "saaras:v4", "mode": "codemix", "language_code": "unknown",
        "keyterms": json.dumps(["aloo", "gehu", "dhaan", "sarson", "pyaaz", "sesame", "sesamum", "til", "mandi", "quintal", "Barabanki", "Lucknow", "Kannauj", "Varanasi", "Prayagraj"]),
    }
    pieces: list[bytes] = []
    for name, value in fields.items():
        pieces.extend([f"--{boundary}\r\n".encode(), f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(), str(value).encode(), b"\r\n"])
    pieces.extend([
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode(),
        f"Content-Type: {content_type}\r\n\r\n".encode(), audio, b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ])
    request = Request(
        "https://api.sarvam.ai/speech-to-text", data=b"".join(pieces),
        headers={"api-subscription-key": _key(), "Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST",
    )
    try:
        with urlopen(request, timeout=45, context=ssl.create_default_context(cafile=certifi.where())) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise SpeechProviderUnavailable(f"Sarvam transcription failed ({type(exc).__name__})") from None
    transcript = body.get("transcript") if isinstance(body, dict) else None
    if not isinstance(transcript, str) or not transcript.strip():
        raise SpeechProviderUnavailable("Sarvam returned no transcript")
    return transcript.strip()
