"""Build a deployable one-year, daily Agmarknet history snapshot locally.

The output contains only per-crop, per-day UP aggregates for the crops shown in
the product. It intentionally excludes raw mandi rows, farmer data, and secrets.
Run this locally before deployment; Render only reads the resulting JSON file.
"""

from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from market_data import SNAPSHOT_CROP_KEYS, _read_agmarknet_page, normalize_record


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "seed" / "market_history.json"
LOOKBACK_DAYS = 365
MAX_WORKERS = max(1, int(os.getenv("HISTORY_SNAPSHOT_WORKERS", "1")))
REQUEST_PAUSE_SECONDS = max(0.0, float(os.getenv("HISTORY_SNAPSHOT_PAUSE_SECONDS", "0.35")))


def summary_for_date(report_date: date) -> tuple[list[dict], str | None]:
    """Fetch one official report date and return compact crop aggregates."""
    for attempt in range(5):
        try:
            first = _read_agmarknet_page(report_date.isoformat(), 1)
            rows = list(first["records"])
            for page in range(2, min(first["total_pages"], 20) + 1):
                rows.extend(_read_agmarknet_page(report_date.isoformat(), page)["records"])
            grouped: dict[str, dict] = {}
            for source_row in rows:
                record = normalize_record(source_row)
                if record is None or record["crop_key"] not in SNAPSHOT_CROP_KEYS:
                    continue
                bucket = grouped.setdefault(record["crop_key"], {
                    "commodity": record["commodity"], "prices": [], "arrivals": [],
                })
                bucket["prices"].append(float(record["modal_price"]))
                if record.get("arrival_tonnes") is not None:
                    bucket["arrivals"].append(float(record["arrival_tonnes"]))
            time.sleep(REQUEST_PAUSE_SECONDS)
            return ([{
                "crop_key": crop, "district": "Uttar Pradesh", "market": "UP market aggregate",
                "commodity": bucket["commodity"], "arrival_date": report_date.isoformat(),
                "modal_price": round(sum(bucket["prices"]) / len(bucket["prices"])),
                "arrival_tonnes": round(sum(bucket["arrivals"]), 2) if bucket["arrivals"] else None,
                "source": "Agmarknet 2.0 bundled official daily aggregate",
            } for crop, bucket in grouped.items()], None)
        except Exception as exc:  # Retry transient public-source failures only.
            if attempt == 4:
                return [], f"{report_date.isoformat()}: {type(exc).__name__}"
            time.sleep(2 * (attempt + 1))
    return [], f"{report_date.isoformat()}: retry exhausted"


def main() -> None:
    today = date.today()
    report_dates = [today - timedelta(days=offset) for offset in range(LOOKBACK_DAYS)]
    previous: dict = {}
    try:
        previous = json.loads(OUTPUT.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        pass
    points: list[dict] = list(previous.get("points", [])) if isinstance(previous.get("points"), list) else []
    completed_dates = {point.get("arrival_date") for point in points if isinstance(point, dict)}
    report_dates = [report_date for report_date in report_dates if report_date.isoformat() not in completed_dates]
    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [pool.submit(summary_for_date, report_date) for report_date in report_dates]
        for future in as_completed(futures):
            daily_points, failure = future.result()
            points.extend(daily_points)
            if failure:
                failures.append(failure)
    unique = {(point["crop_key"], point["arrival_date"]): point for point in points}
    points = sorted(unique.values(), key=lambda point: (point["crop_key"], point["arrival_date"]))
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "Agmarknet 2.0 public dashboard",
        "scope": "Uttar Pradesh daily crop aggregates for forecasting",
        "history_days_requested": LOOKBACK_DAYS,
        "source_dates_processed": len(completed_dates) + len(report_dates) - len(failures),
        "points": points,
        "source_dates_without_data_or_unavailable": sorted(failures),
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({"points": len(points), "failed_dates": len(failures), "output": str(OUTPUT)}))


if __name__ == "__main__":
    main()
