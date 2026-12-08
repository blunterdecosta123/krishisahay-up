<div align="center">
  <img src="dist/logo.png" alt="KrishiSahay UP logo" width="116" />
  <h1>KrishiSahay UP</h1>
  <p><strong>Voice-first mandi intelligence for Uttar Pradesh farmers</strong></p>
  <p>Official market observations · MSP guardrails · Hindi voice advisory</p>
  <p>
    <img src="https://img.shields.io/badge/Frontend-HTML%20%7C%20CSS%20%7C%20JavaScript-1B6633" alt="Frontend: HTML, CSS, and JavaScript" />
    <img src="https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
    <img src="https://img.shields.io/badge/Market%20data-Agmarknet%202.0-D99A16" alt="Agmarknet 2.0 market data" />
  </p>
</div>

<p align="center">
  <img src="dist/up-field.png" alt="KrishiSahay UP farmers and local market hero artwork" width="100%" />
</p>

KrishiSahay UP helps farmers compare imported mandi prices, review official minimum support price (MSP) references, and explore market options by district. Prices, alerts, charts, and freshness details come from imported official reports or are shown as unavailable; the app does not fill data gaps with estimates presented as facts.

## 🌟 Key highlights

- **Official market signals:** Mandi comparisons and MSP distress alerts use imported Uttar Pradesh observations and dated government references.
- **Voice-first Hindi advisory:** Farmers can speak or type a query, review the transcript, and listen to a short Hindi response.
- **District-aware mandi routes:** Compare eligible mandi reports and road distances from a selected district or an optional device location.
- **Source freshness:** Reporting dates and stale-data status are shown with the market information.
- **Official scheme links:** Read-only listings point to the UP Agriculture Department feed without deciding eligibility or benefits.
- **Clear data limits:** Missing reports, unverified charges, and unavailable estimates remain marked as unavailable.

## 🏗️ Architecture

```mermaid
flowchart LR
    farmer[Farmer] --> browser[Static web app<br/>dist/]
    browser -->|REST API| api[FastAPI service<br/>backend/main.py]
    browser -->|Voice WebSocket| api

    sync[Protected Agmarknet sync] --> api
    api <-->|Import and verified records| agmarknet[Agmarknet 2.0]
    api <-->|Market archive| store[(Upstash Redis<br/>or local SQLite)]
    api <-->|Short-lived session state| sessions[(Upstash Redis)]

    api -->|Optional spatial lookup| postgis[(PostGIS)]
    api -->|Fallback reviewed points| locations[UP district anchors<br/>and mandi pins]
    api <-->|Road distance| osrm[OSRM / OpenStreetMap]
    api <-->|Transcription and Hindi audio| sarvam[Sarvam]
    api <-->|Read-only scheme listings| agr[UP AgriDarshan]
    api -->|Prices, routes, and advisory| browser
```

The browser serves the farmer interface and sends requests to FastAPI. The API validates imported Uttar Pradesh market observations before storing and serving them. Voice, route, and scheme features call their respective external providers through the backend; provider credentials stay server-side.

## 📁 Project structure

```text
.
├── backend/
│   ├── main.py              FastAPI routes and application setup
│   ├── advisory.py          Deterministic advisory and MSP comparisons
│   ├── market_data.py       Agmarknet import, validation, and storage
│   ├── locations.py         Reviewed UP points and road-distance lookups
│   ├── schemes.py           Read-only UP scheme feed
│   ├── session_store.py     Privacy-limited Redis session storage
│   └── test_market_data.py  Market data checks
└── dist/
    ├── index.html           Farmer-facing interface
    ├── app.js               Browser behavior and API requests
    ├── styles.css           Main responsive design system
    ├── logo.png             KrishiSahay UP logo
    ├── up-field.png         Hero artwork
    └── icons/               UI icon assets
```

## 🧰 Technology stack

| Area | Technologies and services |
| :--- | :--- |
| Frontend | Static HTML, CSS, and JavaScript in `dist/` |
| API | Python, FastAPI, and Uvicorn |
| Market records | Agmarknet 2.0, Upstash Redis, or local SQLite for development |
| Spatial lookups | Reviewed Bhuvan / NRSC points, optional PostGIS, and OSRM / OpenStreetMap routing |
| Voice | Sarvam Saaras transcription and Bulbul speech synthesis |
| Scheme listings | UP Agriculture Department AgriDarshan feed |

## 🚀 Quick start

Run the frontend and backend in separate terminals from the repository root.

In terminal 1, serve the static frontend:

```sh
python -m http.server 4173 --directory dist
```

In terminal 2, install the backend dependencies and start the API:

```sh
cd backend
pip install -r requirements.txt
uvicorn main:app --env-file .env --host 127.0.0.1 --port 8000
```

Create `backend/.env` from `backend/.env.example` and add only the integrations you plan to use. The frontend uses the local API at `http://127.0.0.1:8000` for localhost. Never put provider keys in `dist/` or commit `.env`.

## 🧭 Data flow and trust boundaries

1. The protected sync endpoint requests Agmarknet 2.0 records and accepts only validated Uttar Pradesh observations.
2. Validated market records go to Upstash Redis when configured, with SQLite available for local development.
3. The browser loads crop and district options and requests advisories, distress signals, history, and mandi comparisons from FastAPI.
4. Location lookups use reviewed district and mandi points. Optional PostGIS can provide spatial matches; OSRM supplies road routes when available.
5. Voice transcription and speech synthesis use Sarvam through the backend. Scheme listings come from the public UP Agriculture Department feed.
6. The interface displays source dates and unavailable states so missing or stale inputs are not presented as current facts.

## 🔗 Connected features

- Farmer query simulator whose crop and district selectors are populated from the current official Uttar Pradesh import.
- Sarvam realtime speech transcription through a backend proxy. Farmers review the transcript before generating an advisory.
- Sarvam Bulbul text-to-speech endpoint for a short Hindi response audio clip; keys remain server-side.
- Short-lived Redis session APIs for IVR and WhatsApp slot collection. They store only advisory slots and conversation step, never phone numbers, raw audio, or transcripts.
- Direct Agmarknet 2.0 UP market import, durable Redis archive, source reporting dates, and freshness status.
- Official mandi price comparisons routed from the selected district or optional device location. Only routes verified within the selected radius are included.
- Historical price movement from up to one year of imported observations, plus a conservative arrival-informed signal only when at least 30 dated official reports include usable arrival tonnage. The chart renders imported history in brown and a 1-4 day forecast in green only when rolling backtests beat the last-price baseline; it remains a planning signal, not a guaranteed buyer quote or sell/hold instruction.
- Official UP Agriculture Department scheme and guideline listings fetched read-only from the public AgriDarshan service, cached for up to six hours. The app does not decide farmer eligibility, application status, funding availability, or district allocation.
- Optional PostGIS location layer for district anchors and mandi pins. When it is not configured, the app safely continues with the reviewed Bhuvan pins and UP district-centroid proxies.
- Dated, linked central MSP references and published UP paddy policy links. Live procurement center availability and farmer eligibility are not connected.
- District distress signals comparing imported MSP crop observations with the applicable central MSP. Cost-floor and demand-volume alerts are unavailable because verified district cost and farmer activity data are not integrated.
- UP Mandi Parishad console with alert filtering and CSV export from the current verified alert feed.

## 🛡️ Data limits

No illustrative prices, arrivals, trends, distress counts, mandi counts, or farmer-query totals are substituted. A price comparison is not a live buyer quote. Net proceeds remain unavailable until an operator-approved transport rate card is configured. Even then, the net figure excludes mandi, loading, storage, spoilage, and buyer-specific fees until those are independently verified.

## 🚚 Transport rate card

Configure these backend environment variables with approved rupee amounts before relying on the transport and net-estimate columns:

- `TRANSPORT_SMALL_BASE_INR` and `TRANSPORT_SMALL_PER_KM_INR` for loads of 1–10 quintals.
- `TRANSPORT_MEDIUM_BASE_INR` and `TRANSPORT_MEDIUM_PER_KM_INR` for loads of 11–25 quintals.
- `TRANSPORT_LARGE_BASE_INR` and `TRANSPORT_LARGE_PER_KM_INR` for loads of 26–200 quintals.
- `TRANSPORT_OWN_VEHICLE_BASE_INR` and `TRANSPORT_OWN_VEHICLE_PER_KM_INR` when the farmer selects own vehicle.

For every routed official mandi report, the app calculates `gross = official modal price × quintals`, `transport = base + (road km × per-km rate)`, and `net estimate = gross − transport`. It deliberately does not supply default transport prices.

Approximate mandi coordinates use Bhuvan / NRSC pins; unpinned markets use district-center proxies. OSRM routing uses OpenStreetMap road data. Device coordinates are sent for the current route request and are not saved by this app.

## 🗺️ Optional PostGIS and scheme configuration

Set `POSTGIS_DATABASE_URL` to a managed PostgreSQL database with PostGIS available. On the first lookup, KrishiSahay creates the spatial tables and seeds the reviewed district-centre and mandi-pin records. An unavailable database falls back safely to those same reviewed in-app points; it never invents a location.

By default, scheme updates use the public UP Agriculture Department AgriDarshan API. `UP_SCHEME_API_BASE` may only point to the official UP Agriculture hosts, and `SCHEME_CACHE_TTL_SECONDS` controls the cache (default: six hours). Scheme entries are source links, not an eligibility or benefit decision.

## 🔌 Market data API

- `GET /api/v1/market/status` reports configured feed and archived-record freshness.
- `GET /api/v1/market/options` returns every commodity and district represented by the imported Agmarknet UP records.
- `GET /api/v1/market/history?commodity=potato` returns up to the configured official-history window, measured movement, and an arrival-informed forecast only when its data-quality rules are met.
- `GET /api/v1/spatial/status` reports whether managed PostGIS is serving spatial lookups or the reviewed fallback points are active.
- `GET /api/v1/govt/schemes?crop=wheat&district=Barabanki` reads the public UP Agriculture Department scheme feed and returns its source link and retrieval status.
- `GET /api/v1/mandis/compare?crop=potato&qty=10&district=Barabanki&radius_km=60` returns verified routes and official reports.
- `GET /api/v1/govt/distress` returns signals supported by imported reports and official MSP references.
- `POST /api/v1/advisory/query` returns the full deterministic farmer advisory.
- `POST /api/v1/sync/agmarknet` imports UP Agmarknet observations and requires `X-Sync-Token`. An authorised one-time historical import may use `?history_days=365`; the daily scheduler should omit this parameter.
- `POST /api/v1/voice/synthesize` returns Sarvam-generated WAV response audio.
- `POST`, `GET`, and `PATCH /api/v1/sessions` manage privacy-limited Redis session state; `GET /api/v1/sessions/status` reports configuration only.

Configure a strong `SYNC_ADMIN_TOKEN` in `backend/.env` to enable protected imports. The importer calls Agmarknet 2.0 directly, validates Uttar Pradesh state, crop/district names, price fields, and reporting dates, then stores the records in Upstash Redis when configured. `MARKET_DB_PATH` remains the local development fallback. `AGMARKNET_LOOKBACK_DAYS` defaults to `2` for daily overlap. For an initial one-year history backfill, an administrator calls the same protected route once with `?history_days=365`; it does not alter the normal daily job. `FORECAST_HISTORY_DAYS` defaults to `365`, while `FORECAST_TRAINING_DAYS` defaults to the most recent `180` reported days so the model can adapt to current conditions.

## 🎙️ Voice and external channels

The browser microphone uses Sarvam Saaras realtime ASR via `ws://`/`wss://` at `/ws/voice`. Add `SARVAM_API_KEY` to the backend environment and set `ALLOWED_ORIGINS` to the exact frontend origins. The secret never reaches browser code.

Feature-phone IVR is ready at `POST /webhooks/twilio/voice/incoming` and `/webhooks/twilio/voice/recording`: a Twilio caller records a short query, the backend fetches it only in memory, transcribes it through Sarvam, and returns an honest Hindi TwiML response. Set `PUBLIC_BASE_URL`, `TWILIO_ACCOUNT_SID`, and `TWILIO_AUTH_TOKEN`, then configure the public HTTPS incoming-call webhook in Twilio. Requests are signature-verified.

WhatsApp text and short voice-note intake are ready at `GET`/`POST /webhooks/whatsapp`. Meta verifies the GET handshake; POST requests require `X-Hub-Signature-256`. The backend downloads a voice note only in memory, transcribes it with Sarvam, and replies with the advisory as a WhatsApp text message. Configure `META_APP_SECRET`, `META_WHATSAPP_VERIFY_TOKEN`, `META_WHATSAPP_ACCESS_TOKEN`, and `META_WHATSAPP_PHONE_NUMBER_ID`, then register the deployed HTTPS URL in Meta. Native WhatsApp calling needs separate Meta Business Calling API access and a business approval; it is not substituted with a simulated call.

Before publishing the Meta app, set the app's Privacy Policy URL to the deployed static page at `/privacy.html`. The static site also provides `/data-deletion.html` for the corresponding data-deletion instructions. An unpublished Meta app receives dashboard test events only; it does not forward live WhatsApp messages to the callback.

Verified district cost floors and live procurement-centre capacity remain future work. A hosted daily Agmarknet sync must write to the shared Upstash Redis archive rather than the local SQLite development fallback.
