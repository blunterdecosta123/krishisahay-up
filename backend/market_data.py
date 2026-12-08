"""UP-wide importer for the official Agmarknet 2.0 market dashboard."""

from __future__ import annotations

import os
import ssl
import sqlite3
import hashlib
import json
import re
from functools import lru_cache
from datetime import date, datetime, time, timezone, timedelta
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import certifi
from zoneinfo import ZoneInfo

from session_store import SessionStoreUnavailable, _command as session_redis_command


AGMARKNET_API_ROOT = "https://api.agmarknet.gov.in/v1/dashboard-data/"
AGMARKNET_UP_STATE_ID = 34
UP_NAMES = {"uttar pradesh", "up"}
IST = ZoneInfo("Asia/Kolkata")
SNAPSHOT_CROP_KEYS = {"potato", "wheat", "paddy", "mustard", "onion"}
CROP_ALIASES = {
    "potato": "potato", "aloo": "potato", "आलू": "potato",
    "wheat": "wheat", "gehu": "wheat", "गेहूं": "wheat",
    "paddy": "paddy", "rice": "paddy", "धान": "paddy",
    "mustard": "mustard", "rapeseed & mustard": "mustard", "sarson": "mustard", "सरसों": "mustard",
    "onion": "onion", "प्याज": "onion", "pyaaz": "onion",
    "sesame": "sesamum", "sesamum": "sesamum", "til": "sesamum", "तिल": "sesamum",
}
DISTRICT_CANONICAL = {
    "barabanki": "Barabanki", "lucknow": "Lucknow", "kannauj": "Kannauj",
    "kannuj": "Kannauj", "varanasi": "Varanasi", "prayagraj": "Prayagraj",
}
FIELD_ALIASES = {
    "state": ("state", "state_name"), "district": ("district", "district_name"), "market": ("market", "mandi", "market_name"),
    "commodity": ("commodity", "crop", "cmdt_name"), "variety": ("variety",), "grade": ("grade",),
    "arrival_date": ("arrival_date", "arrival date", "date", "reported_date"),
    "min_price": ("min_price", "min price"), "max_price": ("max_price", "max price"),
    "modal_price": ("modal_price", "modal price", "as_on"),
    "arrival_tonnes": ("arrival_tonnes", "arrival tonnes", "arrivals", "arrival_qty", "arrival quantity", "cumm_arr"),
}


def crop_key_for(commodity: str) -> str:
    """Make every commodity reported by Agmarknet selectable without a fixed crop list."""
    normalized = commodity.strip().casefold()
    if normalized in CROP_ALIASES:
        return CROP_ALIASES[normalized]
    key = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")
    if not key:
        raise ValueError("Commodity name cannot be normalized")
    return key[:100]


def database_path() -> Path:
    configured = os.getenv("MARKET_DB_PATH")
    return Path(configured) if configured else Path(__file__).resolve().parent / "data" / "market.db"


@lru_cache(maxsize=1)
def _bundled_history_snapshot() -> list[dict[str, Any]]:
    """Load the versioned, compact history asset once per application process."""
    path = Path(__file__).resolve().parent / "seed" / "market_history.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    points = payload.get("points") if isinstance(payload, dict) else None
    return [point for point in points if isinstance(point, dict)] if isinstance(points, list) else []


def _bundled_history_rows(crop_key: str, earliest: int) -> list[dict[str, Any]]:
    return [
        point for point in _bundled_history_snapshot()
        if point.get("crop_key") == crop_key
        and isinstance(point.get("arrival_date"), str)
        and _record_score(point["arrival_date"]) >= earliest
    ]


REDIS_PREFIX = "krishisahay:market:v1"


def _use_redis_store() -> bool:
    """Use durable Upstash storage in hosted deployments; SQLite remains useful locally."""
    configured = os.getenv("MARKET_DATA_STORE", "auto").strip().casefold()
    if configured == "redis":
        return True
    if configured == "sqlite":
        return False
    return bool(os.getenv("UPSTASH_REDIS_REST_URL", "").strip() and os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip())


def _redis_settings() -> tuple[str, str]:
    def environment_value(name: str) -> str:
        value = os.getenv(name, "").strip()
        return value[1:-1].strip() if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'} else value

    url = environment_value("UPSTASH_REDIS_REST_URL").rstrip("/")
    token = environment_value("UPSTASH_REDIS_REST_TOKEN")
    if not url or not token:
        raise RuntimeError("Upstash Redis market-data storage is not configured")
    return url, token


def _redis_commands(commands: list[list[str]]) -> list[Any]:
    """Execute one or more Redis REST commands without exposing connection details."""
    url, token = _redis_settings()
    if not commands:
        return []

    def send(batch: list[list[str]]) -> list[Any]:
        endpoint = url if len(batch) == 1 else f"{url}/pipeline"
        payload: Any = batch[0] if len(batch) == 1 else batch
        request = Request(endpoint, data=json.dumps(payload, separators=(",", ":")).encode("utf-8"), headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=20, context=ssl.create_default_context(cafile=certifi.where())) as response:
                body = json.loads(response.read().decode("utf-8"))
        except (HTTPError, OSError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Redis market-data request failed ({type(exc).__name__})") from None
        replies = body if isinstance(body, list) else [body]
        results: list[Any] = []
        for reply in replies:
            if not isinstance(reply, dict) or reply.get("error"):
                raise RuntimeError("Redis market-data storage rejected a request")
            results.append(reply.get("result"))
        return results

    if len(commands) == 1:
        try:
            return [session_redis_command(commands[0])]
        except SessionStoreUnavailable as exc:
            raise RuntimeError(str(exc)) from None
    try:
        return send(commands)
    except RuntimeError:
        # Session storage proves the single-command REST endpoint is available.
        # Some managed Redis gateways disable the optional pipeline route.
        if len(commands) == 1:
            raise
        try:
            return [session_redis_command(command) for command in commands]
        except SessionStoreUnavailable as exc:
            raise RuntimeError(str(exc)) from None


def _redis_key(*parts: str) -> str:
    return ":".join((REDIS_PREFIX, *parts))


def _record_identity(record: dict[str, Any]) -> str:
    identity = "|".join(str(record[field]) for field in ("district", "market", "commodity", "variety", "grade", "arrival_date"))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _record_score(arrival_date: str) -> int:
    return datetime.fromisoformat(arrival_date).date().toordinal()


def _redis_rows(record_ids: list[str]) -> list[dict[str, Any]]:
    if not record_ids:
        return []
    raw = _redis_commands([["MGET", *[_redis_key("record", item) for item in record_ids]]])[0]
    if not isinstance(raw, list):
        return []
    rows: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        try:
            parsed = json.loads(item)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            rows.append(parsed)
    return rows


def _store_redis_records(records: list[dict[str, Any]]) -> None:
    """Persist observations and compact indexes without one write per index per row."""
    commands: list[list[str]] = []
    by_crop: dict[str, list[str]] = {}
    by_crop_district: dict[tuple[str, str], list[str]] = {}
    record_ids: list[str] = []
    markets: set[str] = set()
    crops: set[str] = set()
    districts: set[str] = set()
    crop_labels: dict[str, str] = {}
    for record in records:
        record_id = _record_identity(record)
        score = str(_record_score(record["arrival_date"]))
        crop = record["crop_key"]
        district = record["district"].casefold()
        commands.append(["SET", _redis_key("record", record_id), json.dumps(record, separators=(",", ":"))])
        by_crop.setdefault(crop, []).extend((score, record_id))
        by_crop_district.setdefault((crop, district), []).extend((score, record_id))
        record_ids.append(record_id)
        markets.add(f"{record['district']}\u001f{record['market']}")
        crops.add(crop)
        districts.add(record["district"])
        crop_labels[crop] = str(record["commodity"])
    commands.extend([["ZADD", _redis_key("crop", crop), *values] for crop, values in by_crop.items()])
    commands.extend([["ZADD", _redis_key("crop-district", crop, district), *values] for (crop, district), values in by_crop_district.items()])
    if record_ids:
        commands.extend((
            ["SADD", _redis_key("records"), *record_ids],
            ["SADD", _redis_key("markets"), *sorted(markets)],
            ["SADD", _redis_key("crops"), *sorted(crops)],
            ["SADD", _redis_key("districts"), *sorted(districts)],
        ))
    if crop_labels:
        label_fields = [value for crop in sorted(crop_labels) for value in (crop, crop_labels[crop])]
        commands.append(["HSET", _redis_key("crop-labels"), *label_fields])
    for offset in range(0, len(commands), 100):
        _redis_commands(commands[offset:offset + 100])


def _store_redis_history_summaries(records: list[dict[str, Any]]) -> int:
    """Store one official UP-wide daily point per crop for long forecast history."""
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for record in records:
        key = (record["crop_key"], record["arrival_date"])
        bucket = grouped.setdefault(key, {"commodity": record["commodity"], "prices": [], "arrivals": []})
        bucket["prices"].append(float(record["modal_price"]))
        if record.get("arrival_tonnes") is not None:
            bucket["arrivals"].append(float(record["arrival_tonnes"]))
    commands: list[list[str]] = []
    for (crop, arrival_date), bucket in grouped.items():
        point = {
            "district": "Uttar Pradesh", "market": "UP market aggregate", "commodity": bucket["commodity"],
            "arrival_date": arrival_date, "modal_price": round(sum(bucket["prices"]) / len(bucket["prices"])),
            "arrival_tonnes": round(sum(bucket["arrivals"]), 2) if bucket["arrivals"] else None,
            "source": "Agmarknet 2.0 daily UP aggregate",
        }
        commands.extend((
            ["SET", _redis_key("history-point", crop, arrival_date), json.dumps(point, separators=(",", ":"))],
            ["ZADD", _redis_key("history", crop), str(_record_score(arrival_date)), arrival_date],
        ))
    for offset in range(0, len(commands), 100):
        _redis_commands(commands[offset:offset + 100])
    return len(grouped)


def _redis_history_summaries(crop_key: str, earliest: int) -> list[dict[str, Any]]:
    dates = _redis_commands([[
        "ZRANGEBYSCORE", _redis_key("history", crop_key), str(earliest), "+inf",
    ]])[0]
    if not isinstance(dates, list) or not dates:
        return []
    values: list[Any] = []
    for offset in range(0, len(dates), 100):
        batch = ["MGET", *[_redis_key("history-point", crop_key, str(day)) for day in dates[offset:offset + 100]]]
        reply = _redis_commands([batch])[0]
        values.extend(reply if isinstance(reply, list) else [])
    rows: list[dict[str, Any]] = []
    for value in values:
        try:
            row = json.loads(value) if isinstance(value, str) else None
        except json.JSONDecodeError:
            row = None
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _redis_price_rows(crop_key: str, district: str, *, limit: int) -> list[dict[str, Any]]:
    canonical = DISTRICT_CANONICAL.get(district.casefold(), district)
    record_ids = _redis_commands([[
        "ZREVRANGE", _redis_key("crop-district", crop_key, canonical.casefold()), "0", "499",
    ]])[0]
    latest: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in _redis_rows(record_ids if isinstance(record_ids, list) else []):
        key = (str(row.get("market", "")), str(row.get("variety", "")), str(row.get("grade", "")))
        if key in latest:
            continue
        arrival_date = str(row["arrival_date"])
        latest[key] = {
            "district": canonical, "market": row["market"], "commodity": row["commodity"],
            "variety": row.get("variety", ""), "grade": row.get("grade", ""), "reported_on": arrival_date,
            "freshness": "fresh" if (datetime.now(IST) - datetime.combine(datetime.fromisoformat(arrival_date).date(), time.min, IST)).total_seconds() <= 48 * 3600 else "stale",
            "min_price_inr_per_quintal": row["min_price"], "max_price_inr_per_quintal": row["max_price"],
            "modal_price_inr_per_quintal": row["modal_price"], "arrival_tonnes": row.get("arrival_tonnes"),
            "source": row["source"], "price_kind": "official_daily_market_observation",
        }
        if len(latest) >= limit:
            break
    return list(latest.values())


def _agmarknet_payload(report_date: str, page: int) -> dict[str, Any]:
    """Agmarknet 2.0's public dashboard contract for all Uttar Pradesh markets."""
    return {
        "dashboard": "cumm_data_sp", "date": report_date,
        "group": [100000], "commodity": [100001], "state": [AGMARKNET_UP_STATE_ID],
        "district": [100007], "market": [100009], "market_type": [100004],
        "grades": [100011], "variety": [100021], "page": page, "limit": 500, "format": "json",
    }


def _read_agmarknet_page(report_date: str, page: int, *, fetcher=None) -> dict[str, Any]:
    payload = _agmarknet_payload(report_date, page)
    request = Request(
        AGMARKNET_API_ROOT,
        data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        headers={"User-Agent": "KrishiSahay-UP/1.0", "Content-Type": "application/json"},
        method="POST",
    )
    response_context = urlopen(request, timeout=30, context=ssl.create_default_context(cafile=certifi.where())) if fetcher is None else fetcher(request, timeout=30)
    with response_context as response:
        body = json.loads(response.read())
    if not isinstance(body, dict):
        raise RuntimeError("Unexpected Agmarknet 2.0 response")
    # Keep a small compatibility seam for deterministic unit tests and old archive fixtures.
    if isinstance(body.get("records"), list):
        return {"records": body["records"], "total_pages": 1}
    records = body.get("data", {}).get("records") if isinstance(body.get("data"), dict) else None
    if not isinstance(records, list):
        raise RuntimeError(str(body.get("message", "Unexpected Agmarknet 2.0 response"))[:240])
    pagination = body.get("pagination") if isinstance(body.get("pagination"), dict) else {}
    return {"records": records, "total_pages": max(1, int(pagination.get("total_pages", 1) or 1))}


def _official_source_rows(*, fetcher=None, lookback_days: int | None = None, through_date: date | None = None) -> list[dict[str, Any]]:
    """Fetch configured recent Agmarknet reporting dates, including every UP page."""
    last_error: RuntimeError | None = None
    collected: list[dict[str, Any]] = []
    # Daily jobs retain a two-day overlap by default. An authenticated, one-time
    # backfill can request a deeper window without turning every daily import
    # into an expensive historical scan.
    configured_days = int(os.getenv("AGMARKNET_LOOKBACK_DAYS", "2"))
    requested_days = configured_days if lookback_days is None else lookback_days
    lookback_days = max(1, min(int(requested_days), 365))
    anchor_date = through_date or datetime.now(IST).date()
    for offset in range(lookback_days):
        report_date = (anchor_date - timedelta(days=offset)).isoformat()
        try:
            first = _read_agmarknet_page(report_date, 1, fetcher=fetcher)
        except RuntimeError as exc:
            last_error = exc
            continue
        rows = list(first["records"])
        for page in range(2, min(first["total_pages"], 20) + 1):
            rows.extend(_read_agmarknet_page(report_date, page, fetcher=fetcher)["records"])
        collected.extend(rows)
    if collected:
        return collected
    raise last_error or RuntimeError("Agmarknet 2.0 returned no Uttar Pradesh records")


def _sync_agmarknet_redis(*, fetcher=None, lookback_days: int | None = None, through_date: date | None = None, summary_only: bool = False) -> dict[str, Any]:
    """Import official Agmarknet 2.0 UP records into shared Upstash storage."""
    started = datetime.now(timezone.utc).isoformat()
    seen = saved = 0
    try:
        source_rows = _official_source_rows(fetcher=fetcher, lookback_days=lookback_days, through_date=through_date)
        seen = len(source_rows)
        records: list[dict[str, Any]] = []
        for source_row in source_rows:
            record = normalize_record(source_row)
            if record is not None:
                record.update(source="Agmarknet 2.0", imported_at=datetime.now(timezone.utc).isoformat())
                records.append(record)
        saved = _store_redis_history_summaries(records) if summary_only else len(records)
        if not summary_only:
            _store_redis_records(records)
        result = {"status": "ok", "records_seen": seen, "records_saved": saved, "summary_only": summary_only, "lookback_days": lookback_days or int(os.getenv("AGMARKNET_LOOKBACK_DAYS", "2")), "through_date": through_date.isoformat() if through_date else None, "finished_at": datetime.now(timezone.utc).isoformat()}
        _redis_commands([["SET", _redis_key("last-sync"), json.dumps({**result, "started_at": started, "message": "Agmarknet 2.0 UP import completed"}, separators=(",", ":"))]])
        return result
    except Exception as exc:
        message = str(exc)[:240] if isinstance(exc, RuntimeError) else (f"Agmarknet 2.0 returned HTTP {exc.code}" if isinstance(exc, HTTPError) else f"Import failed ({type(exc).__name__})")
        failure = {"status": "error", "records_seen": seen, "records_saved": saved, "finished_at": datetime.now(timezone.utc).isoformat(), "started_at": started, "message": message}
        try:
            _redis_commands([["SET", _redis_key("last-sync"), json.dumps(failure, separators=(",", ":"))]])
        except RuntimeError:
            pass
        raise RuntimeError(message) from None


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
    if not commodity:
        raise ValueError("Commodity is missing")
    crop_key = crop_key_for(commodity)
    district = str(_field(row, "district") or "").strip()
    market = str(_field(row, "market") or "").strip()
    arrival_date = str(_field(row, "arrival_date") or "").strip()
    if not district or not market or not arrival_date:
        raise ValueError("Required location or arrival date is missing")
    district = DISTRICT_CANONICAL.get(district.casefold(), district)
    # Agmarknet 2.0 currently returns DD-MM-YYYY; retain older official formats too.
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            arrival_date = datetime.strptime(arrival_date[:10], fmt).date().isoformat()
            break
        except ValueError:
            continue
    else:
        raise ValueError("Unrecognized arrival_date format")
    try:
        modal = float(_field(row, "modal_price"))
        minimum = float(_field(row, "min_price") or modal)
        maximum = float(_field(row, "max_price") or modal)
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
        "state": "Uttar Pradesh", "district": district, "market": market,
        "commodity": commodity, "crop_key": crop_key,
        "variety": str(_field(row, "variety") or "").strip(),
        "grade": str(_field(row, "grade") or "").strip(), "arrival_date": arrival_date,
        "min_price": minimum, "max_price": maximum, "modal_price": modal, "arrival_tonnes": arrival_tonnes,
    }


def latest_market_prices(crop_key: str, district: str, *, limit: int = 20) -> list[dict[str, Any]]:
    """Return current official observations for any imported Uttar Pradesh district."""
    if _use_redis_store():
        return _redis_price_rows(crop_key, district, limit=limit)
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


def latest_up_market_prices(crop_key: str, *, limit: int = 100) -> list[dict[str, Any]]:
    """Latest official observations for a commodity across every imported UP district."""
    if _use_redis_store():
        record_ids = _redis_commands([[
            "ZREVRANGE", _redis_key("crop", crop_key), "0", str(max(limit * 20, 499)),
        ]])[0]
        latest: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        for row in _redis_rows(record_ids if isinstance(record_ids, list) else []):
            key = (str(row.get("district", "")), str(row.get("market", "")), str(row.get("variety", "")), str(row.get("grade", "")))
            if key in latest:
                continue
            latest[key] = {
                "district": row["district"], "market": row["market"], "commodity": row["commodity"],
                "variety": row.get("variety", ""), "grade": row.get("grade", ""), "reported_on": row["arrival_date"],
                "freshness": "fresh" if (datetime.now(IST) - datetime.combine(datetime.fromisoformat(row["arrival_date"]).date(), time.min, IST)).total_seconds() <= 48 * 3600 else "stale",
                "min_price_inr_per_quintal": row["min_price"], "max_price_inr_per_quintal": row["max_price"],
                "modal_price_inr_per_quintal": row["modal_price"], "arrival_tonnes": row.get("arrival_tonnes"),
                "source": row["source"], "price_kind": "official_market_observation",
            }
            if len(latest) >= limit:
                break
        return list(latest.values())
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT district,market,commodity,variety,grade,arrival_date,min_price,max_price,modal_price,arrival_tonnes,source "
            "FROM mandi_prices WHERE crop_key=? ORDER BY arrival_date DESC, market COLLATE NOCASE", (crop_key,)
        ).fetchall()
        latest: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        for row in rows:
            key = (row["district"], row["market"], row["variety"], row["grade"])
            if key in latest:
                continue
            latest[key] = {
                "district": row["district"], "market": row["market"], "commodity": row["commodity"], "variety": row["variety"], "grade": row["grade"], "reported_on": row["arrival_date"],
                "freshness": "fresh" if (datetime.now(IST) - datetime.combine(datetime.fromisoformat(row["arrival_date"]).date(), time.min, IST)).total_seconds() <= 48 * 3600 else "stale",
                "min_price_inr_per_quintal": row["min_price"], "max_price_inr_per_quintal": row["max_price"], "modal_price_inr_per_quintal": row["modal_price"],
                "arrival_tonnes": row["arrival_tonnes"], "source": row["source"], "price_kind": "official_market_observation",
            }
            if len(latest) >= limit:
                break
        return list(latest.values())
    finally:
        conn.close()


def latest_pilot_market_prices(crop_key: str, *, limit: int = 100) -> list[dict[str, Any]]:
    """Backward-compatible name retained for callers upgraded to UP-wide data."""
    return latest_up_market_prices(crop_key, limit=limit)


def forecast_history_days() -> int:
    """Number of official reporting dates retained for model-quality checks."""
    try:
        # The deployed service may predate the Render Blueprint environment
        # variables. Keep the product's intended one-year history even when
        # that setting has not yet been explicitly added in the dashboard.
        return max(30, min(int(os.getenv("FORECAST_HISTORY_DAYS", "365")), 365))
    except ValueError:
        return 365


def market_price_history(crop_key: str, *, days: int | None = None) -> list[dict[str, Any]]:
    """Return imported official UP observations for measured historical signals."""
    days = forecast_history_days() if days is None else max(1, min(int(days), 365))
    if _use_redis_store():
        earliest = (datetime.now(IST).date().toordinal() - int(days))
        # The deployed snapshot covers long history. Redis is consulted only
        # for the recent detail window, avoiding a full raw-history read on
        # every chart request.
        recent_earliest = max(earliest, datetime.now(IST).date().toordinal() - 14)
        record_ids = _redis_commands([[
            "ZRANGEBYSCORE", _redis_key("crop", crop_key), str(recent_earliest), "+inf",
        ]])[0]
        rows = _redis_rows(record_ids if isinstance(record_ids, list) else [])
        detailed = [{
            "district": row["district"], "market": row["market"], "commodity": row["commodity"],
            "arrival_date": row["arrival_date"], "modal_price": row["modal_price"],
            "arrival_tonnes": row.get("arrival_tonnes"), "source": row["source"],
        } for row in rows]
        detailed_dates = {row["arrival_date"] for row in detailed}
        summarized = _redis_history_summaries(crop_key, earliest)
        summary_dates = {row["arrival_date"] for row in summarized}
        return detailed + summarized + [
            row for row in _bundled_history_rows(crop_key, earliest)
            if row["arrival_date"] not in detailed_dates and row["arrival_date"] not in summary_dates
        ]
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT district,market,commodity,arrival_date,modal_price,arrival_tonnes,source "
            "FROM mandi_prices WHERE crop_key=? AND arrival_date >= date('now', ?) ORDER BY arrival_date, market COLLATE NOCASE",
            (crop_key, f"-{int(days)} days"),
        ).fetchall()
        detailed = [dict(row) for row in rows]
        # Keep local development behaviour consistent with the Redis-backed
        # deployment: recent detailed imports take precedence, while the
        # compact bundled snapshot fills older dates without duplicating them.
        earliest = datetime.now(IST).date().toordinal() - int(days)
        detailed_dates = {str(row["arrival_date"]) for row in detailed}
        return detailed + [
            row for row in _bundled_history_rows(crop_key, earliest)
            if row["arrival_date"] not in detailed_dates
        ]
    finally:
        conn.close()


def market_options() -> dict[str, list[dict[str, str]]]:
    """Expose only commodities and districts actually present in imported UP records."""
    if _use_redis_store():
        values = _redis_commands([
            ["SMEMBERS", _redis_key("crops")],
            ["SMEMBERS", _redis_key("districts")],
            ["HGETALL", _redis_key("crop-labels")],
        ])
        crops = sorted({str(value) for value in (values[0] if isinstance(values[0], list) else [])})
        districts = sorted({str(value) for value in (values[1] if isinstance(values[1], list) else [])})
        raw_labels = values[2] if len(values) > 2 else {}
        labels = {str(key): str(value) for key, value in raw_labels.items()} if isinstance(raw_labels, dict) else {}
    else:
        conn = _connect()
        try:
            crops = [str(row[0]) for row in conn.execute("SELECT DISTINCT crop_key FROM mandi_prices ORDER BY crop_key").fetchall()]
            districts = [str(row[0]) for row in conn.execute("SELECT DISTINCT district FROM mandi_prices ORDER BY district COLLATE NOCASE").fetchall()]
        finally:
            conn.close()
    if not _use_redis_store():
        conn = _connect()
        try:
            labels = {str(row["crop_key"]): str(row["commodity"]) for row in conn.execute("SELECT crop_key, commodity FROM mandi_prices GROUP BY crop_key ORDER BY crop_key").fetchall()}
        finally:
            conn.close()
    return {
        "crops": [{"key": crop, "label": labels.get(crop, crop.replace("-", " ").title())} for crop in crops],
        "districts": [{"key": district, "label": district} for district in districts],
    }


def sync_agmarknet(*, fetcher=None, lookback_days: int | None = None, through_date: date | None = None, summary_only: bool = False) -> dict[str, Any]:
    if _use_redis_store():
        return _sync_agmarknet_redis(fetcher=fetcher, lookback_days=lookback_days, through_date=through_date, summary_only=summary_only)
    started = datetime.now(timezone.utc).isoformat()
    saved = seen = 0
    conn = _connect()
    try:
        rows = _official_source_rows(fetcher=fetcher, lookback_days=lookback_days, through_date=through_date)
        seen = len(rows)
        for row in rows:
            record = normalize_record(row)
            if record is None:
                continue
            record.update(source="Agmarknet 2.0", imported_at=datetime.now(timezone.utc).isoformat())
            columns = tuple(record)
            conn.execute(
                f"INSERT INTO mandi_prices ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)}) "
                "ON CONFLICT(district, market, commodity, variety, grade, arrival_date) DO UPDATE SET "
                "min_price=excluded.min_price,max_price=excluded.max_price,modal_price=excluded.modal_price,arrival_tonnes=excluded.arrival_tonnes,imported_at=excluded.imported_at",
                tuple(record[c] for c in columns),
            )
            saved += 1
        conn.commit()
        if seen == 0:
            raise RuntimeError("The official feed returned no records")
        result = {"status": "ok", "records_seen": seen, "records_saved": saved, "lookback_days": lookback_days or int(os.getenv("AGMARKNET_LOOKBACK_DAYS", "2")), "through_date": through_date.isoformat() if through_date else None, "finished_at": datetime.now(timezone.utc).isoformat()}
        conn.execute("INSERT INTO sync_runs(started_at,finished_at,status,records_seen,records_saved,message) VALUES(?,?,?,?,?,?)", (started,result["finished_at"],"ok",seen,saved,"Agmarknet 2.0 UP import completed"))
        conn.commit()
        return result
    except Exception as exc:
        finished = datetime.now(timezone.utc).isoformat()
        safe_message = str(exc)[:240] if isinstance(exc, RuntimeError) else (f"Agmarknet 2.0 returned HTTP {exc.code}" if isinstance(exc, HTTPError) else f"Import failed ({type(exc).__name__})")
        conn.execute("INSERT INTO sync_runs(started_at,finished_at,status,records_seen,records_saved,message) VALUES(?,?,?,?,?,?)", (started,finished,"error",seen,saved,safe_message))
        conn.commit()
        if isinstance(exc, RuntimeError):
            raise
        raise RuntimeError(safe_message) from None
    finally:
        conn.close()


def sync_status() -> dict[str, Any]:
    if _use_redis_store():
        fresh_cutoff = str(datetime.now(IST).date().toordinal() - 1)
        commands = [["SCARD", _redis_key("records")], ["SCARD", _redis_key("markets")], ["GET", _redis_key("last-sync")], ["SMEMBERS", _redis_key("crops")]]
        values = _redis_commands(commands)
        crop_keys = [str(crop) for crop in values[3]] if isinstance(values[3], list) else []
        commands = [["ZCOUNT", _redis_key("crop", crop), fresh_cutoff, "+inf"] for crop in crop_keys]
        fresh_values = _redis_commands(commands) if commands else []
        count = int(values[0] or 0)
        market_count = int(values[1] or 0)
        fresh = sum(int(value or 0) for value in fresh_values)
        last = None
        if isinstance(values[2], str):
            try:
                parsed = json.loads(values[2])
                last = parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                last = None
        return {
            "configured": True, "source": "Agmarknet 2.0",
            "storage": "upstash_redis", "stored_up_records": count, "stored_up_markets": market_count,
            "fresh_up_records": fresh, "stale_up_records": max(0, count - fresh),
            "fresh_percent": round(fresh / count * 100, 1) if count else None, "last_sync": last,
            "advisory_ready": bool(count),
            "note": "Official Agmarknet 2.0 UP observations are stored in shared Upstash Redis. Freshness is measured from the reporting date.",
        }
    conn = _connect()
    try:
        count = conn.execute("SELECT COUNT(*) FROM mandi_prices").fetchone()[0]
        market_count = conn.execute("SELECT COUNT(DISTINCT district || '|' || market) FROM mandi_prices").fetchone()[0]
        fresh_cutoff = (datetime.now(IST).date()).isoformat()
        fresh = conn.execute("SELECT COUNT(*) FROM mandi_prices WHERE arrival_date >= date(?, '-1 day')", (fresh_cutoff,)).fetchone()[0]
        stale = max(0, count - fresh)
        last = conn.execute("SELECT finished_at,status,records_seen,records_saved,message FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()
        return {
            "configured": True,
            "source": "Agmarknet 2.0",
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
