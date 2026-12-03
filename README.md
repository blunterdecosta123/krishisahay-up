# KrishiSahay UP

UP-only browser prototype for the KrishiSahay farmer market advisory and Mandi Parishad console.

## Run locally

Serve `dist/` as a static site. For example:

```sh
python3 -m http.server 4173 --directory dist
```

Then open `http://localhost:4173`.

## Working in this prototype

- Farmer query simulator for potato, wheat, paddy, mustard, and onion in five UP districts.
- Nearby mandi ranking with load-tier transport, handling, optional own vehicle, and cold-storage assumptions.
- MSP and non-MSP branches. MSP rate and procurement window are deliberately not fabricated; they require a verified live official table.
- UP district alert queue and CSV export.
- Data freshness status with exact reporting dates and an explicit stale label.
- Demo sync control, optional browser speech recognition, and spoken summary playback where supported.
- Scroll reveal and low-motion hero particle treatment, with reduced-motion support.

## Data boundary

All prices, arrivals, cost floors, trend signals, and counts in the prototype are illustrative sample records. They are not live Agmarknet, UP e-Mandi, e-Kharid, or CACP data. The sync control updates a demo timestamp only. No IVR, WhatsApp, voice API, backend, model service, or government feed is connected yet.

## Next integration stage

Add a FastAPI service and persistence layer, then connect verified UP Agmarknet/e-Mandi data, official CACP MSP and UP e-Kharid dates, cold-storage registry, and Bhashini/Sarvam/telecom credentials. Keep financial recommendations deterministic and use language services only for speech/slot extraction and narration.
