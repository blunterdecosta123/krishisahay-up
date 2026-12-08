"""Short lived, server-side proxy for Sarvam realtime ASR."""

import asyncio
import base64
import json
import os
import ssl
import time
import hmac
import hashlib
from datetime import date
from typing import Literal
from collections import defaultdict, deque
from urllib.parse import parse_qsl, urlencode
from urllib.request import Request as UrlRequest, urlopen

import websockets
import certifi
from fastapi import FastAPI, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi import Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from advisory import AdvisoryRequest, CROPS, MSP_TABLE, _observed_price_trend, arrival_informed_forecast, build_advisory, forecast_price_series
from locations import nearest_district, spatial_status, start_spatial_warmup
from market_data import forecast_history_days, latest_market_prices, latest_up_market_prices, market_options, market_price_history, sync_agmarknet, sync_status
from schemes import official_schemes
from session_store import (
    SessionStoreUnavailable,
    analytics_store_status,
    anonymized_signal_summary,
    clear_channel_context,
    create_session,
    claim_whatsapp_message,
    complete_whatsapp_message,
    get_session,
    get_channel_context,
    record_anonymized_signal,
    release_whatsapp_message,
    session_store_status,
    save_channel_context,
    update_session,
)
from sarvam import SpeechProviderUnavailable, synthesize
from sarvam import transcribe_audio
from channel_helpers import concise_hindi_reply, extract_slots, missing_slots, twiml_say
from whatsapp import WhatsAppUnavailable, download_media, incoming_messages, send_text, whatsapp_status

app = FastAPI(title="KrishiSahay UP voice gateway")
TLS_CONTEXT = ssl.create_default_context(cafile=certifi.where())

DEFAULT_ORIGINS = "http://127.0.0.1:4173,http://localhost:4173,https://krishisahay-up-1.onrender.com"
ALLOWED_ORIGINS = {
    origin.strip().rstrip("/")
    for origin in os.getenv("ALLOWED_ORIGINS", DEFAULT_ORIGINS).split(",")
    if origin.strip()
}
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(ALLOWED_ORIGINS),
    allow_methods=["GET", "POST"],
    allow_headers=["content-type", "x-sync-token"],
)


@app.on_event("startup")
async def warm_spatial_reference_layer() -> None:
    """Do not make initial voice or WhatsApp replies wait for PostGIS setup."""
    start_spatial_warmup()


class SessionSlots(BaseModel):
    """Only fields required to resume an advisory; no identity or raw message."""
    model_config = ConfigDict(extra="forbid")
    crop: str | None = Field(default=None, min_length=1, max_length=100)
    qty_quintals: int | None = Field(default=None, ge=1, le=200)
    district: str | None = Field(default=None, min_length=1, max_length=100)
    cold_storage: bool | None = None
    own_vehicle: bool | None = None


class SessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: Literal["collecting", "ready_for_advisory"] = "collecting"
    slots: SessionSlots = Field(default_factory=SessionSlots)


class SessionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: Literal["collecting", "ready_for_advisory"] | None = None
    slots: SessionSlots = Field(default_factory=SessionSlots)


class SpeechSynthesisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2500)
    language_code: Literal["hi-IN", "en-IN"] = "hi-IN"


class SlotExtractionRequest(BaseModel):
    """A transcript to match against the current official selector catalogue."""
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2500)


def _public_url(path: str) -> str:
    base = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if not base.startswith("https://"):
        raise HTTPException(status_code=503, detail="PUBLIC_BASE_URL must be configured as an HTTPS URL")
    return f"{base}{path}"


async def _form_data(request: Request) -> dict[str, str]:
    raw = (await request.body()).decode("utf-8", errors="replace")
    return {key: value for key, value in parse_qsl(raw, keep_blank_values=True)}


def _verify_twilio(request: Request, form: dict[str, str]) -> None:
    """Reject unauthenticated provider webhooks; the exact public URL is signed."""
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    signature = request.headers.get("x-twilio-signature", "")
    if not token or not signature:
        raise HTTPException(status_code=401, detail="Twilio webhook authentication is not configured or invalid")
    signed = _public_url(request.url.path) + "".join(key + form[key] for key in sorted(form))
    digest = base64.b64encode(hmac.new(token.encode(), signed.encode(), hashlib.sha1).digest()).decode()
    if not hmac.compare_digest(digest, signature):
        raise HTTPException(status_code=401, detail="Invalid Twilio webhook signature")


def _download_twilio_recording(url: str) -> bytes:
    account_sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    if not account_sid or not auth_token or not url.startswith("https://"):
        raise SpeechProviderUnavailable("Twilio recording retrieval is not configured")
    auth = base64.b64encode(f"{account_sid}:{auth_token}".encode()).decode()
    request = UrlRequest(f"{url}.wav", headers={"Authorization": f"Basic {auth}", "User-Agent": "KrishiSahay-UP/1.0"})
    try:
        with urlopen(request, timeout=25, context=TLS_CONTEXT) as response:
            audio = response.read(8_000_001)
    except Exception as exc:
        raise SpeechProviderUnavailable(f"Twilio recording download failed ({type(exc).__name__})") from None
    if len(audio) > 8_000_000:
        raise SpeechProviderUnavailable("Twilio recording exceeded the temporary processing limit")
    return audio


def _verify_meta_signature(body: bytes, signature: str | None) -> None:
    secret = os.getenv("META_APP_SECRET", "").strip()
    if not secret or not signature:
        raise HTTPException(status_code=401, detail="WhatsApp webhook authentication is not configured or invalid")
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=401, detail="Invalid WhatsApp webhook signature")


def _record_signal(channel: str, slots: dict[str, object], *, complete: bool) -> None:
    """Best-effort privacy-limited metrics must never prevent a farmer reply."""
    try:
        record_anonymized_signal(channel=channel, slots=slots, complete=complete)
    except (SessionStoreUnavailable, ValueError) as exc:
        print(f"Anonymized signal unavailable: {type(exc).__name__}")


def _channel_reply(transcript: str, *, channel: str, conversation_id: str | None = None) -> str:
    try:
        options = market_options()
    except Exception:
        # We do not guess an option if the official live selector catalogue is unavailable.
        options = {"crops": [], "districts": []}
    prior_slots: dict[str, object] = {}
    if conversation_id:
        try:
            prior_slots = get_channel_context(channel, conversation_id)
        except (SessionStoreUnavailable, ValueError):
            pass
    slots = {
        **prior_slots,
        **extract_slots(transcript, crops=options["crops"], districts=options["districts"], known_slots=prior_slots),
    }
    missing = missing_slots(slots)
    _record_signal(channel, slots, complete=not missing)
    if missing:
        if conversation_id:
            try:
                save_channel_context(channel, conversation_id, slots)
            except (SessionStoreUnavailable, ValueError):
                pass
        labels = {"crop": "फसल", "qty_quintals": "कितने क्विंटल", "district": "जिला"}
        return "कृपया यह जानकारी भी भेजें: " + ", ".join(labels[field] for field in missing) + "।"
    reply = concise_hindi_reply(build_advisory(AdvisoryRequest(**slots), include_schemes=False))
    if conversation_id:
        try:
            clear_channel_context(channel, conversation_id)
        except (SessionStoreUnavailable, ValueError):
            pass
    return reply


def _ivr_recording_reply(recording_url: str) -> str:
    """Run blocking recording I/O and advisory work away from the ASGI loop."""
    transcript = transcribe_audio(_download_twilio_recording(recording_url), filename="twilio-recording.wav")
    return _channel_reply(transcript, channel="ivr")


def _whatsapp_reply(message: dict[str, str]) -> str:
    """Run blocking media/advisory work away from the ASGI loop."""
    if message["type"] == "audio":
        audio, mime_type = download_media(message["content"])
        transcript = transcribe_audio(audio, filename="whatsapp-voice-note", content_type=mime_type)
    else:
        transcript = message["content"]
    return _channel_reply(transcript, channel="whatsapp", conversation_id=message["from"])

MAX_SESSIONS = int(os.getenv("MAX_VOICE_SESSIONS", "8"))
MAX_SESSION_SECONDS = int(os.getenv("MAX_VOICE_SESSION_SECONDS", "60"))
MAX_AUDIO_BYTES = 12_000
MAX_STARTS_PER_MINUTE = 12
active_sessions = 0
starts_by_ip: dict[str, deque[float]] = defaultdict(deque)


@app.get("/health")
async def health():
    return {
        "status": "ok", "provider": "sarvam", "configured": bool(os.getenv("SARVAM_API_KEY")),
        "market_data": "Agmarknet 2.0",
        # Health probes must stay constant-time.  PostGIS is initialized on
        # demand in a worker thread, never by this platform health endpoint.
        "spatial": spatial_status(initialize=False),
        "session_store": session_store_status(),
        "anonymized_signals": analytics_store_status(),
    }


@app.get("/api/v1/sessions/status")
async def sessions_status():
    """Expose configuration only; never exposes stored session data."""
    return session_store_status()


@app.post("/api/v1/sessions", status_code=201)
async def sessions_create(payload: SessionCreate):
    try:
        return create_session(step=payload.step, slots=payload.slots.model_dump(exclude_none=True))
    except SessionStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/v1/sessions/{session_id}")
async def sessions_get(session_id: str):
    if len(session_id) < 20 or len(session_id) > 80:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        state = get_session(session_id)
    except SessionStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if state is None:
        raise HTTPException(status_code=404, detail="Session not found or expired")
    return {"session_id": session_id, **state}


@app.patch("/api/v1/sessions/{session_id}")
async def sessions_patch(session_id: str, payload: SessionUpdate):
    if len(session_id) < 20 or len(session_id) > 80:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        state = update_session(
            session_id,
            step=payload.step,
            slot_updates=payload.slots.model_dump(exclude_none=True),
        )
    except SessionStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if state is None:
        raise HTTPException(status_code=404, detail="Session not found or expired")
    return state


@app.post("/api/v1/voice/synthesize")
async def voice_synthesize(payload: SpeechSynthesisRequest):
    """Create short response audio without exposing the Sarvam key to a client."""
    try:
        audio, media_type = synthesize(payload.text, language_code=payload.language_code)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SpeechProviderUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(content=audio, media_type=media_type, headers={"Cache-Control": "no-store"})


@app.post("/webhooks/twilio/voice/incoming")
async def twilio_voice_incoming(request: Request):
    """Start a short, consented IVR recording. Configure this URL on a Twilio number."""
    form = await _form_data(request)
    _verify_twilio(request, form)
    action = _public_url("/webhooks/twilio/voice/recording")
    xml = twiml_say(
        "कृषि सहायता में आपका स्वागत है। बीप के बाद फसल, कितने क्विंटल और जिला बोलें। खत्म करने के लिए हैश दबाएं।",
        record_action=action,
    )
    return Response(content=xml, media_type="application/xml")


@app.post("/webhooks/twilio/voice/recording")
async def twilio_voice_recording(request: Request):
    """Process one <=30 second IVR recording in memory, then discard it."""
    form = await _form_data(request)
    _verify_twilio(request, form)
    recording_url = form.get("RecordingUrl", "")
    if not recording_url:
        return Response(content=twiml_say("आवाज रिकॉर्ड नहीं हुई। कृपया दोबारा कॉल करें।"), media_type="application/xml")
    try:
        # Keep IVR and WhatsApp on the same live Agmarknet option catalogue.
        # This also avoids a second, stale parser path for phone calls.
        message = await asyncio.to_thread(_ivr_recording_reply, recording_url)
    except (SpeechProviderUnavailable, ValueError) as exc:
        print(f"IVR processing error: {type(exc).__name__}")
        message = "अभी आपकी आवाज़ की जानकारी नहीं मिल सकी। कृपया कुछ देर बाद कॉल करें या व्हाट्सऐप पर लिखकर भेजें।"
    return Response(content=twiml_say(message), media_type="application/xml")


@app.get("/webhooks/whatsapp")
async def whatsapp_verify(
    mode: str | None = Query(default=None, alias="hub.mode"),
    verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    challenge: str | None = Query(default=None, alias="hub.challenge"),
):
    """Meta's one-time webhook verification handshake."""
    expected = os.getenv("META_WHATSAPP_VERIFY_TOKEN", "").strip()
    if mode == "subscribe" and expected and verify_token and hmac.compare_digest(verify_token, expected):
        return Response(content=challenge or "", media_type="text/plain")
    raise HTTPException(status_code=403, detail="WhatsApp webhook verification failed")


@app.post("/webhooks/whatsapp")
async def whatsapp_incoming(request: Request):
    """Receive a Meta text or voice note once, then reply as text once.

    Meta retries a webhook whenever it previously received a non-2xx response.
    We store only a hashed provider message ID, never the sender or message text,
    so a delayed retry is acknowledged without generating another farmer reply.
    """
    raw = await request.body()
    _verify_meta_signature(raw, request.headers.get("x-hub-signature-256"))
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid WhatsApp webhook body") from exc
    messages = incoming_messages(payload)
    if not messages:
        # Meta also POSTs delivery/read status callbacks to this URL.  Do not
        # mistake those for farmer queries, and never log message content or
        # phone numbers while diagnosing delivery.
        print("WhatsApp webhook: no supported inbound text or audio message")
    for message in messages:
        try:
            lease = claim_whatsapp_message(message["id"])
        except (SessionStoreUnavailable, ValueError) as exc:
            # No reply has been sent. A non-2xx response lets Meta retry safely.
            print(f"WhatsApp de-duplication unavailable: {type(exc).__name__}")
            raise HTTPException(status_code=503, detail="WhatsApp message processing unavailable") from exc
        if lease is None:
            # A previous successful delivery (or current worker) owns this ID.
            print("WhatsApp webhook: duplicate inbound message ignored")
            continue
        try:
            reply = await asyncio.to_thread(_whatsapp_reply, message)
            await asyncio.to_thread(send_text, message["from"], reply)
            print("WhatsApp webhook: reply accepted by Meta")
        except (WhatsAppUnavailable, SpeechProviderUnavailable, ValueError) as exc:
            # The reply was not delivered, so allow Meta's retry to claim this ID again.
            try:
                release_whatsapp_message(message["id"], lease)
            except SessionStoreUnavailable:
                pass
            print(f"WhatsApp message processing unavailable: {exc}")
            raise HTTPException(status_code=503, detail=f"WhatsApp message processing unavailable ({type(exc).__name__})") from exc
        try:
            complete_whatsapp_message(message["id"], lease)
        except SessionStoreUnavailable:
            # The answer was delivered. Acknowledging prevents an unnecessary retry;
            # the short processing lease remains as a temporary safety net.
            print("WhatsApp de-duplication completion unavailable")
    return {"status": "accepted"}


@app.get("/api/v1/channels/status")
async def channels_status():
    return {
        "ivr": {"configured": bool(os.getenv("TWILIO_ACCOUNT_SID", "").strip() and os.getenv("TWILIO_AUTH_TOKEN", "").strip() and os.getenv("PUBLIC_BASE_URL", "").strip())},
        "whatsapp": whatsapp_status(),
        "sessions": session_store_status(),
    }


@app.post("/api/v1/advisory/query")
async def advisory_query(request: AdvisoryRequest):
    slots = request.model_dump(exclude_none=True)
    _record_signal("web", slots, complete=True)
    return await asyncio.to_thread(build_advisory, request)


@app.post("/api/v1/advisory/extract-slots")
async def advisory_extract_slots(request: SlotExtractionRequest):
    """Extract browser speech fields with the same bilingual rules as IVR and WhatsApp."""
    try:
        options = market_options()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Official crop and district options are unavailable") from exc
    slots = extract_slots(request.text, crops=options["crops"], districts=options["districts"])
    return {"slots": slots}


@app.get("/api/v1/analytics/signals")
async def analytics_signals(days: int = 7):
    """Mandi Parishad's aggregate demand view, intentionally without personal data."""
    try:
        return anonymized_signal_summary(days=days)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SessionStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/v1/mandis/compare")
async def mandi_compare(crop: str, qty: int, district: str, radius_km: int = 60):
    if radius_km < 1 or radius_km > 150:
        raise HTTPException(status_code=422, detail="radius_km must be between 1 and 150")
    try:
        request = AdvisoryRequest(crop=crop, qty_quintals=qty, district=district, radius_km=radius_km)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Invalid crop, quantity, or Uttar Pradesh district") from exc
    result = await asyncio.to_thread(build_advisory, request)
    rows = [row for row in result["official_price_comparisons"] if row.get("road_distance_km") is not None and row["road_distance_km"] <= radius_km]
    return {"crop": crop, "district": district, "radius_km": radius_km, "mandis": rows, "data_mode": result["data_mode"]}


@app.get("/api/v1/market/status")
async def market_status():
    return sync_status()


@app.get("/api/v1/market/options")
async def market_options_endpoint():
    """Dynamic selectors for all commodities and districts currently reported by Agmarknet."""
    return market_options()


@app.get("/api/v1/spatial/status")
async def spatial_layer_status():
    """Configuration-safe status of PostGIS location lookups and fallback points."""
    return await asyncio.to_thread(spatial_status)


@app.get("/api/v1/spatial/nearest-district")
async def spatial_nearest_district(latitude: float = Query(..., ge=-90, le=90), longitude: float = Query(..., ge=-180, le=180)):
    match = await asyncio.to_thread(nearest_district, latitude, longitude)
    if match is None:
        raise HTTPException(status_code=404, detail="No reviewed district location is available")
    district, distance_km = match
    return {"district": district, "distance_km": round(distance_km, 1)}


@app.get("/api/v1/govt/schemes")
async def govt_schemes(crop: str | None = None, district: str | None = None):
    if crop is not None and len(crop) > 100:
        raise HTTPException(status_code=422, detail="Crop is invalid")
    if district is not None and len(district) > 100:
        raise HTTPException(status_code=422, detail="District is invalid")
    return official_schemes(crop=crop, district=district)


@app.get("/api/v1/market/history")
async def market_history(commodity: str):
    if not commodity or len(commodity) > 100:
        raise HTTPException(status_code=422, detail="Commodity is required")
    history_days = forecast_history_days()
    rows = market_price_history(commodity, days=history_days)
    daily: dict[str, list[float]] = {}
    for row in rows:
        daily.setdefault(row["arrival_date"], []).append(float(row["modal_price"]))
    series = [{"reported_on": day, "modal_price_inr_per_quintal": round(sum(prices) / len(prices), 2)} for day, prices in sorted(daily.items())]
    forecast = arrival_informed_forecast(rows)
    forecast_series = forecast_price_series(rows, horizon_days=4)
    trend = _observed_price_trend(rows)
    trend["forecast_available"] = bool(forecast.get("available"))
    return {"crop": commodity, "series": series, "forecast_series": forecast_series, "trend": trend, "arrival_forecast": forecast, "history_window_days": history_days, "source_rows": len(rows), "source": "Agmarknet 2.0 imported UP observations", "forecast_available": bool(forecast.get("available"))}


@app.get("/api/v1/govt/distress")
async def govt_distress(district: str | None = None, commodity: str | None = None):
    """Return only alerts derivable from imported UP prices and official MSP references."""
    if district and len(district) > 100:
        raise HTTPException(status_code=422, detail="District is invalid")
    if commodity and len(commodity) > 100:
        raise HTTPException(status_code=422, detail="Commodity is invalid")
    alerts = []
    requested_district = district.casefold() if district else None
    for crop in ([commodity] if commodity else list(MSP_TABLE)):
        reference = MSP_TABLE.get(crop, {}).get("current")
        if not reference:
            continue
        # Read each commodity once across UP, rather than fetching every crop/district
        # pair independently. This keeps the dashboard responsive as new districts arrive.
        for row in latest_up_market_prices(crop, limit=2_000):
            if requested_district and row["district"].casefold() != requested_district:
                continue
            price = row["modal_price_inr_per_quintal"]
            floor = reference["rate_inr_per_quintal"]
            if price < floor:
                alerts.append({
                    "district": row["district"], "crop": crop, "market": row["market"],
                    "modal_price_inr_per_quintal": price, "reference_floor_inr_per_quintal": floor,
                    "gap_pct": round((floor - price) / floor * 100, 2),
                    "severity": "high" if (floor - price) / floor >= 0.05 else "medium",
                    "reported_on": row["reported_on"], "freshness": row["freshness"],
                    "reference_name": reference["marketing_season"],
                    "source": row["source"], "reference_url": reference["source_url"],
                })
    alerts.sort(key=lambda alert: (alert["gap_pct"], alert["reported_on"]), reverse=True)
    return {"alerts": alerts, "alert_count": len(alerts), "basis": "official_imports_vs_central_msp", "unavailable": "Non-MSP cost-floor alerts require verified district crop cost-of-cultivation data; no sample floors are used.", "demand_volume": None}


@app.post("/api/v1/sync/agmarknet")
async def agmarknet_sync(
    x_sync_token: str | None = Header(default=None),
    history_days: int | None = Query(default=None, ge=1, le=365),
    through_date: date | None = Query(default=None, description="Last official reporting date to import; omit for today."),
    summary_only: bool = Query(default=False, description="Store daily crop aggregates for long-horizon forecasting."),
):
    expected = os.getenv("SYNC_ADMIN_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Sync admin token is not configured")
    if not x_sync_token or not hmac.compare_digest(x_sync_token, expected):
        raise HTTPException(status_code=401, detail="Invalid sync authorization")
    try:
        return sync_agmarknet(lookback_days=history_days, through_date=through_date, summary_only=summary_only)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)[:240]) from exc


def provider_url() -> str:
    params = urlencode(
        {
            "language_code": "auto",
            "model": "saaras:v4",
            "stream_type": "fast",
            "mode": "codemix",
            "endpointing": "vad",
            "encoding": "linear16",
            "sample_rate": "16000",
            "prompt": "Indian farmer speaking about crops, quintals, mandi prices and Uttar Pradesh districts",
            "keyterms": json.dumps(
                [
                    "aloo", "potato", "gehu", "wheat", "dhaan", "paddy", "sarson", "mustard",
                    "pyaaz", "onion", "sesame", "sesamum", "til", "Barabanki", "Lucknow", "Kannauj", "Varanasi", "Prayagraj",
                    "quintal", "mandi", "Dubagga",
                ]
            ),
        }
    )
    endpoint = os.getenv("SARVAM_REALTIME_URL", "wss://api.sarvam.ai/speech-to-text-realtime/ws")
    return f"{endpoint}?{params}"


def client_ip(websocket: WebSocket) -> str:
    forwarded = websocket.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
    return forwarded or (websocket.client.host if websocket.client else "unknown")


def allow_start(ip: str) -> bool:
    now = time.monotonic()
    recent = starts_by_ip[ip]
    while recent and now - recent[0] > 60:
        recent.popleft()
    if len(recent) >= MAX_STARTS_PER_MINUTE:
        return False
    recent.append(now)
    return True


@app.websocket("/ws/voice")
async def voice_proxy(client: WebSocket):
    global active_sessions

    origin = client.headers.get("origin", "").rstrip("/")
    api_key = os.getenv("SARVAM_API_KEY")
    if origin not in ALLOWED_ORIGINS:
        await client.close(code=1008, reason="Origin not allowed")
        return
    if not api_key:
        await client.accept()
        await client.send_json({"type": "error", "message": "Speech service is not configured on the backend yet."})
        await client.close(code=1011)
        return
    if active_sessions >= MAX_SESSIONS or not allow_start(client_ip(client)):
        await client.accept()
        await client.send_json({"type": "error", "message": "Voice service is busy. Please try again in a minute."})
        await client.close(code=1013)
        return

    active_sessions += 1
    await client.accept()
    try:
        async with websockets.connect(
            provider_url(),
            additional_headers={"API-SUBSCRIPTION-KEY": api_key},
            ssl=TLS_CONTEXT,
            max_size=1_000_000,
            open_timeout=12,
            close_timeout=3,
        ) as upstream:
            await client.send_json({"type": "connected"})
            deadline = time.monotonic() + MAX_SESSION_SECONDS

            async def browser_to_provider():
                while time.monotonic() < deadline:
                    payload = await asyncio.wait_for(client.receive_json(), timeout=max(1, deadline - time.monotonic()))
                    event = payload.get("event") if isinstance(payload, dict) else None
                    if event == "audio_input":
                        encoded = payload.get("audio", "")
                        try:
                            if len(encoded) > 20_000:
                                raise ValueError("audio chunk too large")
                            raw = base64.b64decode(encoded, validate=True)
                            if len(raw) > MAX_AUDIO_BYTES or len(raw) % 2:
                                raise ValueError("audio chunk has invalid size")
                        except (ValueError, TypeError):
                            await client.send_json({"type": "error", "message": "Audio chunk was invalid. Please retry."})
                            return
                        await upstream.send(json.dumps(payload))
                    elif event in {"ping", "flush", "end"}:
                        await upstream.send(json.dumps({"event": event}))
                        if event == "end":
                            return
                    else:
                        await client.send_json({"type": "error", "message": "Unsupported voice event."})

            async def provider_to_browser():
                async for message in upstream:
                    if isinstance(message, bytes):
                        continue
                    await client.send_text(message)

            sender = asyncio.create_task(browser_to_provider())
            receiver = asyncio.create_task(provider_to_browser())
            done, pending = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
            if sender in done and receiver in pending and not sender.cancelled() and sender.exception() is None:
                try:
                    await asyncio.wait_for(receiver, timeout=4)
                except (asyncio.TimeoutError, Exception):
                    pass
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for task in done:
                if task.exception():
                    raise task.exception()
    except WebSocketDisconnect:
        pass
    except asyncio.TimeoutError:
        try:
            await client.send_json({"type": "error", "message": "Voice session timed out. Please start again."})
        except Exception:
            pass
    except Exception as exc:
        print(f"ASR proxy error: {type(exc).__name__}")
        try:
            await client.send_json({"type": "error", "message": "Speech service connection failed. You can type the query instead."})
        except Exception:
            pass
    finally:
        active_sessions = max(0, active_sessions - 1)
        try:
            await client.close()
        except Exception:
            pass
