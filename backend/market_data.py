"""UP-only importer for the data.gov.in Agmarknet daily price resource."""

from __future__ import annotations

import os
import ssl
import sqlite3
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import certifi
from zoneinfo import ZoneInfo


RESOURCE_ID = "9ef84268-d588-465a-a308-a864a43d0070"
API_ROOT = "https://api.data.gov.in/resource"
UP_NAMES = {"uttar pradesh", "up"}
IST = ZoneInfo("Asia/Kolkata")
CROP_ALIASES = {
    "potato": "potato", "aloo": "potato", "आलू": "potato",
    "wheat": "wheat", "gehu": "wheat", "गेहूं": "wheat",
    "paddy": "paddy", "rice": "paddy", "धान": "paddy",
    "mustard": "mustard", "rapeseed & mustard": "mustard", "sarson": "mustard", "सरसों": "mustard",
    "onion": "onion", "प्याज": "onion", "pyaaz": "onion",
}
DISTRICT_CANONICAL = {
    "barabanki": "Barabanki", "lucknow": "Lucknow", "kannauj": "Kannauj",
    "kannuj": "Kannauj", "varanasi": "Varanasi", "prayagraj": "Prayagraj",
}
FIELD_ALIASES = {
    "state": ("state",), "district": ("district",), "market": ("market", "mandi"),
    "commodity": ("commodity", "crop"), "variety": ("variety",), "grade": ("grade",),
    "arrival_date": ("arrival_date", "arrival date", "date"),
    "min_price": ("min_price", "min price"), "max_price": ("max_price", "max price"),
    "modal_price": ("modal_price", "modal price"),
    "arrival_tonnes": ("arrival_tonnes", "arrival tonnes", "arrivals", "arrival_qty", "arrival quantity"),
}


def database_path() -> Path:
    configured = os.getenv("MARKET_DB_PATH")
    return Path(configured) if configured else Path(__file__).resolve().parent / "data" / "market.db"


def _connect() -> sqlite3.Connection:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS mandi_prices (
            state TEXT NOT NULL, district TEXT NOT NULL, market TEXT NOT NULL,
            commodity TEXT NOT NULL, crop_key TEXT NOT NULL, variety TEXT NOT NULL DEFAULT '',
            grade TEXT NOT NULL DEFAULT '', arrival_date TEXT NOT NULL,
            min_price REAL NOT NULL, max_price REAL NOT NULL, modal_price REAL NOT NULL,
            arrival_tonnes REAL,
            source TEXT NOT NULL, imported_at TEXT NOT NULL,
            PRIMARY KEY (district, market, commodity, variety, grade, arrival_date)
        );
        CREATE TABLE IF NOT EXISTS sync_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL,
            finished_at TEXT NOT NULL, status TEXT NOT NULL, records_seen INTEGER NOT NULL,
            records_saved INTEGER NOT NULL, message TEXT NOT NULL
        );
    """)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(mandi_prices)")}
    if "arrival_tonnes" not in columns:
        conn.execute("ALTER TABLE mandi_prices ADD COLUMN arrival_tonnes REAL")
    return conn


def _field(row: dict[str, Any], name: str) -> Any:
    normalized = {str(k).strip().lower().replace("_", " "): v for k, v in row.items()}
    for alias in FIELD_ALIASES[name]:
        if alias.replace("_", " ") in normalized:
            return normalized[alias.replace("_", " ")]
    return None


def normalize_record(row: dict[str, Any]) -> dict[str, Any] | None:
    state = str(_field(row, "state") or "").strip()
    if state.casefold() not in UP_NAMES:
        return None
    commodity = str(_field(row, "commodity") or "").strip()
    crop_key = CROP_ALIASES.get(commodity.casefold())
    if not crop_key:
        return None
    district = str(_field(row, "district") or "").strip()
    market = str(_field(row, "market") or "").strip()
    arrival_date = str(_field(row, "arrival_date") or "").strip()
    if not district or not market or not arrival_date:
        raise ValueError("Required location or arrival date is missing")
    # data.gov.in timestamps are normally DD/MM/YYYY; normalize to ISO for storage.
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            arrival_date = datetime.strptime(arrival_date[:10], fmt).date().isoformat()
            break
        except ValueError:
            continue
    else:
        raise ValueError("Unrecognized arrival_date format")
    try:
        minimum = float(_field(row, "min_price"))
        maximum = float(_field(row, "max_price"))
        modal = float(_field(row, "modal_price"))
    except (TypeError, ValueError):
        raise ValueError("Price fields must be numeric") from None
    if min(minimum, maximum, modal) < 0 or minimum > maximum or not minimum <= modal <= maximum:
        raise ValueError("Price range is inconsistent")
    raw_arrivals = _field(row, "arrival_tonnes")
    try:
        arrival_tonnes = float(raw_arrivals) if raw_arrivals not in (None, "", "NA", "na", "-", "0") else None
    except (TypeError, ValueError):
        arrival_tonnes = None
    if arrival_tonnes is not None and arrival_tonnes < 0:
        raise ValueError("Arrival tonnage cannot be negative")
    return {
        "state": "Uttar Pradesh", "district": DISTRICT_CANONICAL.get(district.casefold(), district), "market": market,
        "commodity": commodity, "crop_key": crop_key,
        "variety": str(_field(row, "variety") or "").strip(),
        "grade": str(_field(row, "grade") or "").strip(), "arrival_date": arrival_date,
        "min_price": minimum, "max_price": maximum, "modal_price": modal, "arrival_tonnes": arrival_tonnes,
    }


def latest_market_prices(crop_key: str, district: str, *, limit: int = 20) -> list[dict[str, Any]]:
    """Return current official observations only for a selected UP pilot district."""
    canonical = DISTRICT_CANONICAL.get(district.casefold(), district)
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT district,market,commodity,variety,grade,arrival_date,min_price,max_price,modal_price,arrival_tonnes,source "
            "FROM mandi_prices WHERE crop_key=? ORDER BY arrival_date DESC, market COLLATE NOCASE",
            (crop_key,),
        ).fetchall()
        latest: dict[tuple[str, str, str], dict[str, Any]] = {}
        for row in rows:
            if DISTRICT_CANONICAL.get(row["district"].casefold(), row["district"]) != canonical:
                continue
            key = (row["market"], row["variety"], row["grade"])
            if key in latest:
                continue
            latest[key] = {
                "district": canonical,
                "market": row["market"],
                "commodity": row["commodity"],
                "variety": row["variety"],
                "grade": row["grade"],
                "reported_on": row["arrival_date"],
                "freshness": "fresh" if (datetime.now(IST) - datetime.combine(datetime.fromisoformat(row["arrival_date"]).date(), time.min, IST)).total_seconds() <= 48 * 3600 else "stale",
                "min_price_inr_per_quintal": row["min_price"],
                "max_price_inr_per_quintal": row["max_price"],
                "modal_price_inr_per_quintal": row["modal_price"],
                "arrival_tonnes": row["arrival_tonnes"],
                "source": row["source"],
                "price_kind": "official_daily_market_observation",
            }
        return list(latest.values())[:limit]
    finally:
        conn.close()


def latest_pilot_market_prices(crop_key: str, *, limit: int = 100) -> list[dict[str, Any]]:
    """Latest official observations across the five UP pilot districts."""
    result: list[dict[str, Any]] = []
    for district in sorted(set(DISTRICT_CANONICAL.values())):
        result.extend(latest_market_prices(crop_key, district, limit=limit))
    result.sort(key=lambda row: (row["reported_on"], row["modal_price_inr_per_quintal"]), reverse=True)
    return result[:limit]


def market_price_history(crop_key: str, *, days: int = 30) -> list[dict[str, Any]]:
    """Return imported official UP observations for measured historical signals."""
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT district,market,commodity,arrival_date,modal_price,arrival_tonnes,source "
            "FROM mandi_prices WHERE crop_key=? AND district IN (?, ?, ?, ?, ?) "
            "AND arrival_date >= date('now', ?) ORDER BY arrival_date, market COLLATE NOCASE",
            (crop_key, "Barabanki", "Lucknow", "Kannauj", "Varanasi", "Prayagraj", f"-{int(days)} days"),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def sync_agmarknet(*, fetcher=None) -> dict[str, Any]:
    api_key = os.getenv("DATA_GOV_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("DATA_GOV_API_KEY is not configured")
    resource_id = os.getenv("DATA_GOV_RESOURCE_ID", RESOURCE_ID).strip()
    started = datetime.now(timezone.utc).isoformat()
    base_url = f"{API_ROOT}/{resource_id}"
    saved = seen = 0
    offset = 0
    conn = _connect()
    try:
        while offset < 20_000:
            params = urlencode({"api-key": api_key, "format": "json", "limit": 1000, "offset": offset, "filters[state]": "Uttar Pradesh"})
            request = Request(f"{base_url}?{params}", headers={"User-Agent": "KrishiSahay-UP/1.0"})
            if fetcher is None:
                response_context = urlopen(request, timeout=25, context=ssl.create_default_context(cafile=certifi.where()))
            else:
                response_context = fetcher(request, timeout=25)
            with response_context as response:
                payload = response.read()
            import json
            body = json.loads(payload)
            if not isinstance(body, dict) or not isinstance(body.get("records"), list):
                message = str(body.get("message", "Unexpected data.gov.in response")) if isinstance(body, dict) else "Unexpected data.gov.in response"
                raise RuntimeError(message[:240])
            rows = body["records"]
            seen += len(rows)
            for row in rows:
                record = normalize_record(row)
                if record is None:
                    continue
                record.update(source="data.gov.in/AGMARKNET", imported_at=datetime.now(timezone.utc).isoformat())
                columns = tuple(record)
                conn.execute(
                    f"INSERT INTO mandi_prices ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)}) "
                    "ON CONFLICT(district, market, commodity, variety, grade, arrival_date) DO UPDATE SET "
                    "min_price=excluded.min_price,max_price=excluded.max_price,modal_price=excluded.modal_price,arrival_tonnes=excluded.arrival_tonnes,imported_at=excluded.imported_at",
                    tuple(record[c] for c in columns),
                )
                saved += 1
            conn.commit()
            if len(rows) < 1000:
                break
            offset += len(rows)
        if seen == 0:
            raise RuntimeError("The official feed returned no records")
        result = {"status": "ok", "records_seen": seen, "records_saved": saved, "finished_at": datetime.now(timezone.utc).isoformat()}
        conn.execute("INSERT INTO sync_runs(started_at,finished_at,status,records_seen,records_saved,message) VALUES(?,?,?,?,?,?)", (started,result["finished_at"],"ok",seen,saved,"Import completed"))
        conn.commit()
        return result
    except Exception as exc:
        finished = datetime.now(timezone.utc).isoformat()
        safe_message = str(exc)[:240] if isinstance(exc, RuntimeError) else (f"data.gov.in returned HTTP {exc.code}" if isinstance(exc, HTTPError) else f"Import failed ({type(exc).__name__})")
        if api_key:
            safe_message = safe_message.replace(api_key, "[redacted]")
        conn.execute("INSERT INTO sync_runs(started_at,finished_at,status,records_seen,records_saved,message) VALUES(?,?,?,?,?,?)", (started,finished,"error",seen,saved,safe_message))
        conn.commit()
        if isinstance(exc, RuntimeError):
            raise
        raise RuntimeError(safe_message) from None
    finally:
        conn.close()


def sync_status() -> dict[str, Any]:
    conn = _connect()
    try:
        count = conn.execute("SELECT COUNT(*) FROM mandi_prices").fetchone()[0]
        market_count = conn.execute("SELECT COUNT(DISTINCT district || '|' || market) FROM mandi_prices").fetchone()[0]
        fresh_cutoff = (datetime.now(IST).date()).isoformat()
        fresh = conn.execute("SELECT COUNT(*) FROM mandi_prices WHERE arrival_date >= date(?, '-1 day')", (fresh_cutoff,)).fetchone()[0]
        stale = max(0, count - fresh)
        last = conn.execute("SELECT finished_at,status,records_seen,records_saved,message FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()
        return {
            "configured": bool(os.getenv("DATA_GOV_API_KEY")),
            "resource_id": os.getenv("DATA_GOV_RESOURCE_ID", RESOURCE_ID),
            "stored_up_records": count,
            "stored_up_markets": market_count,
            "fresh_up_records": fresh,
            "stale_up_records": stale,
            "fresh_percent": round(fresh / count * 100, 1) if count else None,
            "last_sync": dict(last) if last else None,
            "advisory_ready": bool(count),
            "note": "Freshness is measured from arrival_date. Arrival tonnage is available only when included by the official feed. Net proceeds require configured transport rates and verified local fees.",
        }
    finally:
        conn.close()
