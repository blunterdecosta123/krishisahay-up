"""Deterministic UP-wide advisory rules over imported official observations."""

from datetime import datetime
import math
import os
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator
from market_data import latest_market_prices, latest_up_market_prices, market_price_history
from locations import DISTANCE_BASIS, ROUTE_SOURCE, district_coordinates, mandi_coordinates, road_route_coordinates_km
from schemes import official_schemes


IST = ZoneInfo("Asia/Kolkata")
# These are retained only for known Hindi labels and linked MSP references. The
# market importer itself accepts every crop and district present in Agmarknet.
DISTRICTS = ("Barabanki", "Lucknow", "Kannauj", "Varanasi", "Prayagraj")
CROPS = ("potato", "wheat", "paddy", "mustard", "onion", "sesamum")
CROP_LABELS = {
    "potato": "Aloo",
    "wheat": "Gehu",
    "paddy": "Dhaan",
    "mustard": "Sarson",
    "onion": "Pyaaz",
    "sesamum": "Til",
}
PERISHABLE = {"potato", "onion"}
MSP_ELIGIBLE = {"wheat", "paddy", "mustard"}
MSP_SOURCE_KHARIF_2026 = "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2260618&lang=1&reg=48"
MSP_SOURCE_RABI_2026 = "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2197694&lang=1&reg=3"
MSP_SOURCE_RABI_2027 = "https://www.pib.gov.in/PressReleaseIframePage.aspx?PRID=2316956&lang=2&reg=48"
MSP_TABLE = {
    "wheat": {
        "crop_name": "Wheat",
        "current": {"marketing_season": "RMS 2026-27", "rate_inr_per_quintal": 2585, "source_url": MSP_SOURCE_RABI_2026, "published_on": "2025-10-01"},
        "upcoming": {"marketing_season": "RMS 2027-28", "rate_inr_per_quintal": 2610, "source_url": MSP_SOURCE_RABI_2027, "published_on": "2026-09-30"},
    },
    "paddy": {
        "crop_name": "Paddy (Common)",
        "current": {"marketing_season": "KMS 2026-27", "rate_inr_per_quintal": 2441, "source_url": MSP_SOURCE_KHARIF_2026, "published_on": "2026-05-13"},
        "alternate_grade": {"crop_name": "Paddy (Grade A)", "rate_inr_per_quintal": 2461},
    },
    "mustard": {
        "crop_name": "Rapeseed / Mustard",
        "current": {"marketing_season": "RMS 2026-27", "rate_inr_per_quintal": 6200, "source_url": MSP_SOURCE_RABI_2026, "published_on": "2025-10-01"},
        "upcoming": {"marketing_season": "RMS 2027-28", "rate_inr_per_quintal": 6613, "source_url": MSP_SOURCE_RABI_2027, "published_on": "2026-09-30"},
    },
}
UP_PADDY_POLICY_SOURCE = "https://information.up.gov.in/admin/UploadDocument/OtherPress/compressed_595e0dbe-4a3c-4534-a9c3-be0da903457a.pdf"
UP_PROCUREMENT_STATUS_SOURCE = "https://www.information.up.gov.in/admin/UploadDocument/OtherPress/compressed_ef640f51-8b30-4e6b-9411-06cf0241a1fc.pdf"
UP_EMANDI_REGISTRATION_URL = "https://emandi.up.gov.in/emandi/Account/IndexNew"


def procurement_guidance(crop: str) -> dict:
    """Expose verified UP policy references without implying live center capacity."""
    if crop == "paddy":
        return {
            "program_available": True,
            "status": "KMS 2026-27 policy window is in progress",
            "season": "KMS 2026-27",
            "regional_windows": [
                {"region": "Western Uttar Pradesh", "start": "2026-10-12", "end": "2027-02-15", "start_basis": "reported purchase start"},
                {"region": "Eastern Uttar Pradesh", "start": "2026-11-01", "end": "2027-02-28", "start_basis": "policy schedule"},
            ],
            "reported_centres": 5047,
            "reported_on": "2026-11-05",
            "district_center_status": "Live center openings, remaining capacity, and farmer eligibility are not available in this prototype. Confirm the current district center and registration requirements on the official portal.",
            "policy_source_url": UP_PADDY_POLICY_SOURCE,
            "status_source_url": UP_PROCUREMENT_STATUS_SOURCE,
            "registration_url": UP_EMANDI_REGISTRATION_URL,
        }
    return {
        "program_available": False,
        "status": "No current UP procurement window is integrated for this crop",
        "season": None,
        "regional_windows": [],
        "reported_centres": None,
        "reported_on": None,
        "district_center_status": "The advisory does not have a verified current UP procurement notice or live center status for this crop. Check the official e-Mandi portal.",
        "policy_source_url": None,
        "status_source_url": None,
        "registration_url": UP_EMANDI_REGISTRATION_URL,
    }

class AdvisoryRequest(BaseModel):
    crop: str = Field(min_length=1, max_length=100)
    qty_quintals: int = Field(ge=1, le=200)
    district: str = Field(min_length=1, max_length=100)
    cold_storage: bool = False
    own_vehicle: bool = False
    radius_km: int = Field(default=60, ge=1, le=150)
    origin_latitude: float | None = Field(default=None, ge=-90, le=90)
    origin_longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def coordinates_must_be_paired(self):
        if (self.origin_latitude is None) != (self.origin_longitude is None):
            raise ValueError("origin latitude and longitude must be provided together")
        return self


def _transport_cost(qty: int, distance_km: int, own_vehicle: bool) -> int | None:
    """Use an operator-configured rate card; never invent a transport quote."""
    if own_vehicle:
        tier = "OWN_VEHICLE"
    else:
        tier = "SMALL" if qty <= 10 else "MEDIUM" if qty <= 25 else "LARGE"
    base = os.getenv(f"TRANSPORT_{tier}_BASE_INR", "").strip()
    per_km = os.getenv(f"TRANSPORT_{tier}_PER_KM_INR", "").strip()
    if not base or not per_km:
        return None
    try:
        base_inr = float(base)
        per_km_inr = float(per_km)
    except ValueError:
        return None
    if base_inr < 0 or per_km_inr < 0:
        return None
    return _round_cash(base_inr + distance_km * per_km_inr)


def _observed_price_trend(rows: list[dict]) -> dict:
    """Describe measured week-over-week modal-price movement; this is not a forecast."""
    by_day: dict[str, list[float]] = {}
    for row in rows:
        by_day.setdefault(row["arrival_date"], []).append(float(row["modal_price"]))
    days = sorted(by_day)
    if len(days) < 6:
        return {"label": "Not enough history", "direction": "unavailable", "delta_pct": None, "arrivals_change": None, "source": "official_imports", "observations": len(days)}
    from datetime import date, timedelta
    end = date.fromisoformat(days[-1])
    current_dates = {day for day in days if end - timedelta(days=6) <= date.fromisoformat(day) <= end}
    previous_dates = {day for day in days if end - timedelta(days=13) <= date.fromisoformat(day) < end - timedelta(days=6)}
    if len(current_dates) < 3 or len(previous_dates) < 3:
        return {"label": "Not enough history", "direction": "unavailable", "delta_pct": None, "arrivals_change": None, "source": "official_imports", "observations": len(days)}
    previous = sum(sum(by_day[day]) / len(by_day[day]) for day in previous_dates) / len(previous_dates)
    recent = sum(sum(by_day[day]) / len(by_day[day]) for day in current_dates) / len(current_dates)
    delta = ((recent - previous) / previous * 100) if previous else None
    if delta is None:
        direction, label = "unavailable", "Not enough history"
    elif delta > 1:
        direction, label = "rising", "Recent reports are higher"
    elif delta < -1:
        direction, label = "falling", "Recent reports are lower"
    else:
        direction, label = "stable", "Recent reports are broadly stable"
    arrivals = [row for row in rows if row.get("arrival_tonnes") is not None]
    arrivals_change = None
    if arrivals:
        arrivals_by_day: dict[str, list[float]] = {}
        for row in arrivals:
            arrivals_by_day.setdefault(row["arrival_date"], []).append(float(row["arrival_tonnes"]))
        arrival_days = sorted(arrivals_by_day)
        if len(arrival_days) >= 6:
            arrival_end = date.fromisoformat(arrival_days[-1])
            current = {d for d in arrival_days if arrival_end - timedelta(days=6) <= date.fromisoformat(d) <= arrival_end}
            previous = {d for d in arrival_days if arrival_end - timedelta(days=13) <= date.fromisoformat(d) < arrival_end - timedelta(days=6)}
            if len(current) >= 3 and len(previous) >= 3:
                old = sum(sum(arrivals_by_day[d]) / len(arrivals_by_day[d]) for d in previous) / len(previous)
                new = sum(sum(arrivals_by_day[d]) / len(arrivals_by_day[d]) for d in current) / len(current)
            else:
                old = new = 0
            arrivals_change = ((new - old) / old * 100) if old else None
    return {"label": label, "direction": direction, "delta_pct": round(delta, 2) if delta is not None else None, "arrivals_change": round(arrivals_change, 2) if arrivals_change is not None else None, "source": "official_imports_week_over_week", "observations": len(days)}


def _solve_linear_system(matrix: list[list[float]], values: list[float]) -> list[float] | None:
    """Small dependency-free Gaussian solver used by the transparent forecast."""
    augmented = [row[:] + [value] for row, value in zip(matrix, values)]
    size = len(values)
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) < 1e-9:
            return None
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(size):
            if row == column:
                continue
            factor = augmented[row][column]
            augmented[row] = [value - factor * pivot_value for value, pivot_value in zip(augmented[row], augmented[column])]
    return [augmented[row][-1] for row in range(size)]


def arrival_informed_forecast(rows: list[dict], horizon_days: int = 7) -> dict:
    """Forecast a short horizon only when official price *and arrival* history supports it.

    The model is deliberately modest: daily UP average modal price is fitted to
    elapsed day and daily reported arrivals. It never changes the selling
    recommendation and it returns unavailable when either signal is too thin.
    """
    daily: dict[str, dict[str, list[float]]] = {}
    for row in rows:
        arrival = row.get("arrival_tonnes")
        try:
            price = float(row["modal_price"])
            arrival_value = float(arrival) if arrival is not None else None
        except (TypeError, ValueError, KeyError):
            continue
        if arrival_value is None or arrival_value <= 0:
            continue
        bucket = daily.setdefault(str(row.get("arrival_date", "")), {"prices": [], "arrivals": []})
        bucket["prices"].append(price)
        bucket["arrivals"].append(arrival_value)
    samples = [
        (day, sum(values["prices"]) / len(values["prices"]), sum(values["arrivals"]) / len(values["arrivals"]))
        for day, values in sorted(daily.items()) if day and values["prices"] and values["arrivals"]
    ]
    if len(samples) < 10:
        return {
            "available": False,
            "reason": "At least 10 dated official reports with arrival quantities are required.",
            "observations": len(samples),
            "arrival_observations": len(samples),
            "method": "arrival_aware_linear_regression",
        }
    # Use the newest 30 reported days; older seasonal behaviour is not implied.
    samples = samples[-30:]
    average_arrival = sum(item[2] for item in samples) / len(samples)
    arrival_scale = max(1e-6, sum((item[2] - average_arrival) ** 2 for item in samples) / len(samples)) ** 0.5
    design = [[1.0, float(index), (arrival - average_arrival) / arrival_scale] for index, (_, _, arrival) in enumerate(samples)]
    prices = [price for _, price, _ in samples]
    normal = [[sum(row[left] * row[right] for row in design) for right in range(3)] for left in range(3)]
    targets = [sum(row[column] * price for row, price in zip(design, prices)) for column in range(3)]
    coefficients = _solve_linear_system(normal, targets)
    if coefficients is None:
        return {
            "available": False,
            "reason": "Arrival history does not vary enough for a reliable model.",
            "observations": len(samples),
            "arrival_observations": len(samples),
            "method": "arrival_aware_linear_regression",
        }
    fitted = [sum(coefficient * feature for coefficient, feature in zip(coefficients, row)) for row in design]
    mean_price = sum(prices) / len(prices)
    residual_sum = sum((actual - predicted) ** 2 for actual, predicted in zip(prices, fitted))
    total_sum = sum((actual - mean_price) ** 2 for actual in prices)
    r_squared = 1 - residual_sum / total_sum if total_sum > 1e-9 else 0.0
    if r_squared < 0.12:
        return {
            "available": False,
            "reason": "Recent official arrivals do not show a stable enough relationship with price.",
            "observations": len(samples),
            "arrival_observations": len(samples),
            "method": "arrival_aware_linear_regression",
            "fit_r_squared": round(r_squared, 2),
        }
    forecast_features = [1.0, float(len(samples) - 1 + horizon_days), (samples[-1][2] - average_arrival) / arrival_scale]
    forecast_value = max(0.0, sum(coefficient * feature for coefficient, feature in zip(coefficients, forecast_features)))
    degrees_of_freedom = max(1, len(samples) - 3)
    error_margin = max(25.0, (residual_sum / degrees_of_freedom) ** 0.5 * 1.65)
    confidence = "moderate" if len(samples) >= 18 and r_squared >= 0.45 else "low"
    return {
        "available": True,
        "method": "arrival_aware_linear_regression",
        "horizon_days": horizon_days,
        "as_of": samples[-1][0],
        "price_inr_per_quintal": _round_cash(forecast_value),
        "range_inr_per_quintal": {"low": _round_cash(max(0, forecast_value - error_margin)), "high": _round_cash(forecast_value + error_margin)},
        "confidence": confidence,
        "observations": len(samples),
        "arrival_observations": len(samples),
        "fit_r_squared": round(r_squared, 2),
        "disclaimer": "Experimental seven-day planning signal from imported official price and arrival reports; it is not a buyer offer or a sell/hold recommendation.",
    }


def _round_cash(amount: float) -> int:
    """Match JavaScript Math.round for positive rupee values."""
    return math.floor(amount + 0.5)


def _straight_line_km(start: tuple[float, float], end: tuple[float, float]) -> float:
    """Fast geographic prefilter before asking the routing service for a road route."""
    start_lon, start_lat = map(math.radians, start)
    end_lon, end_lat = map(math.radians, end)
    angle = math.acos(min(1.0, max(-1.0, math.sin(start_lat) * math.sin(end_lat) + math.cos(start_lat) * math.cos(end_lat) * math.cos(end_lon - start_lon))))
    return 6371.0 * angle


def _official_price_comparisons(request: AdvisoryRequest, rows: list[dict] | None = None) -> list[dict]:
    """Add location-aware routes and clearly provisional cost estimates."""
    rows = rows if rows is not None else latest_up_market_prices(request.crop, limit=2_000)
    comparisons = []
    origin = (
        (request.origin_longitude, request.origin_latitude)
        if request.origin_latitude is not None and request.origin_longitude is not None
        else district_coordinates(request.district)
    )
    # We do not invent a district coordinate. Farmers outside the curated routing
    # coverage still receive their own district's official observations.
    if origin is None:
        return []
    for row in rows:
        yard = mandi_coordinates(row["market"])
        destination = yard or district_coordinates(row["district"])
        if destination is None:
            continue
        # Road distance cannot be shorter than the straight-line distance. This
        # avoids dozens of unnecessary external route calls for distant mandis.
        if _straight_line_km(origin, destination) > request.radius_km:
            continue
        distance = road_route_coordinates_km(origin, destination)
        if yard:
            basis = "Farmer GPS" if request.origin_latitude is not None else "Origin district-centroid proxy"
            basis += " to approximate Bhuvan mandi pin"
        else:
            basis = "Farmer GPS to destination district-centroid proxy" if request.origin_latitude is not None else DISTANCE_BASIS
        item = {**row, "road_distance_km": distance, "distance_basis": basis}
        # A mandi with no routable distance cannot be verified as within radius.
        if distance is None or distance > request.radius_km:
            continue
        gross = row["modal_price_inr_per_quintal"] * request.qty_quintals
        transport = _transport_cost(request.qty_quintals, round(distance), request.own_vehicle)
        item["gross_revenue_inr"] = _round_cash(gross)
        if transport is not None:
            item["estimated_transport_inr"] = transport
            item["estimated_net_inr"] = _round_cash(gross - transport)
            item["estimate_basis"] = "Configured transport rate card; mandi/loading/storage fees are excluded until verified rates are configured."
        else:
            item["estimate_basis"] = "Official gross only. Configure transport rates and obtain local fee quotes before comparing net proceeds."
        item["route_source"] = ROUTE_SOURCE
        comparisons.append(item)
    comparisons.sort(key=lambda item: (item.get("estimated_net_inr") if item.get("estimated_net_inr") is not None else item.get("gross_revenue_inr", 0)), reverse=True)
    return comparisons


def _nearest_official_reports(request: AdvisoryRequest, rows: list[dict]) -> list[dict]:
    """Keep official prices visible when no report can be verified inside the route radius."""
    origin = (
        (request.origin_longitude, request.origin_latitude)
        if request.origin_latitude is not None and request.origin_longitude is not None
        else district_coordinates(request.district)
    )
    if origin is None:
        return []
    candidates = []
    for row in rows:
        destination = mandi_coordinates(row["market"]) or district_coordinates(row["district"])
        if destination is None:
            continue
        candidates.append({
            **row,
            "approx_distance_km": round(_straight_line_km(origin, destination), 1),
            "distance_basis": "Straight-line district/mandi proxy only; no road route or sale recommendation is implied.",
        })
    return sorted(candidates, key=lambda item: item["approx_distance_km"])[:3]


def build_advisory(request: AdvisoryRequest, *, include_schemes: bool = True) -> dict:
    qty = request.qty_quintals
    has_storage = request.cold_storage
    up_observations = latest_up_market_prices(request.crop, limit=2_000)
    official_prices = latest_market_prices(request.crop, request.district)
    official_comparisons = _official_price_comparisons(request, up_observations)
    nearest_reports = _nearest_official_reports(request, up_observations) if not official_comparisons else []
    ranked = [{
        "name": f"{row['market']}, {row['district']}",
        "district": row["district"],
        "distance_km": row.get("road_distance_km"),
        "modal_price_inr_per_quintal": row["modal_price_inr_per_quintal"],
        "reported_at": row["reported_on"],
        "freshness": row["freshness"],
        "road_distance_km": row.get("road_distance_km"),
        "gross_revenue_inr": row.get("gross_revenue_inr"),
        "transport_inr": row.get("estimated_transport_inr"),
        "net_take_home_inr": row.get("estimated_net_inr"),
        "estimate_basis": row.get("estimate_basis"),
    } for row in official_comparisons]
    ranked.sort(key=lambda row: row["net_take_home_inr"] if row["net_take_home_inr"] is not None else row["modal_price_inr_per_quintal"], reverse=True)
    best = ranked[0] if ranked and ranked[0]["net_take_home_inr"] is not None else None
    history = market_price_history(request.crop)
    trend = _observed_price_trend(history)
    forecast = arrival_informed_forecast(history)
    trend["forecast_available"] = bool(forecast.get("available"))
    if not official_comparisons:
        action = "data_unavailable"
        crop_label = CROP_LABELS.get(request.crop, request.crop.replace("-", " ").title())
        reason = (f"Official {crop_label} reports exist in Uttar Pradesh, but no report has a verified road route within {request.radius_km} km of the selected origin. Your district's dated reports are still shown below when available." if up_observations else "No official Agmarknet observation is archived for this commodity in Uttar Pradesh. No sale or hold recommendation was generated.")
    else:
        action = "compare_offers"
        reason = "Compare dated official reports and confirm a current buyer offer. Recent movement is historical context, not a forecast."
    eligible = request.crop in MSP_ELIGIBLE
    return {
        "data_mode": "official_imports_only",
        "data_warning": "Only imported official observations are shown. Missing costs and market reports are left unavailable rather than estimated from sample values. Forecasts appear only when enough official arrival history supports them.",
        "slots": {
            "crop": request.crop,
            "crop_label": CROP_LABELS.get(request.crop, request.crop.replace("-", " ").title()),
            "qty_quintals": qty,
            "district": request.district,
            "state": "Uttar Pradesh",
            "cold_storage": has_storage,
            "own_vehicle": request.own_vehicle,
        },
        "ranked_mandis": ranked[:4],
        "official_market_prices": official_prices,
        "official_price_comparisons": official_comparisons,
        "nearest_official_reports": nearest_reports,
        "official_prices_note": ("Official Agmarknet prices use the farmer's selected location for this request" if request.origin_latitude is not None else "Official prices use the selected district-centroid proxy as the origin") + "; mapped mandi points are approximate, and unmapped markets use district-centroid proxies. Net proceeds require configured transport and verified local fees." if official_comparisons else (f"UP-wide reports exist for this crop, but no verified route is available within {request.radius_km} km of the selected origin." if up_observations else "No official Agmarknet observation is currently archived for this commodity in Uttar Pradesh."),
        "official_comparison_basis": {
            "origin": "Farmer-selected device location (used for this request only)" if request.origin_latitude is not None else (f"{request.district} district-centroid proxy" if district_coordinates(request.district) else "No district-centroid proxy available"),
            "distance_basis": DISTANCE_BASIS,
            "route_source": ROUTE_SOURCE,
            "transport_rate_card": "Operator configured; no estimate is shown until rates are configured",
        },
        "best_mandi": best,
        "trend": trend,
        "arrival_forecast": forecast,
        # External public scheme retrieval is intentionally excluded from IVR
        # and WhatsApp replies so a slow portal cannot delay a farmer channel.
        "official_schemes": official_schemes(crop=request.crop, district=request.district) if include_schemes else None,
        "recommendation": {"action": action, "reason": reason},
        "msp": ({
            "central_msp_eligible": True,
            "status": "official_rate_available; UP procurement availability not connected",
            "crop_name": MSP_TABLE[request.crop]["crop_name"],
            "current": MSP_TABLE[request.crop]["current"],
            "upcoming": MSP_TABLE[request.crop].get("upcoming"),
            "alternate_grade": MSP_TABLE[request.crop].get("alternate_grade"),
            "procurement_status": "UP e-Kharid registration, open window, center availability, and farmer eligibility are not connected; MSP is not a guaranteed sale offer.",
        } if eligible else {
            "central_msp_eligible": False,
            "status": "Central MSP does not apply to this crop",
            "current": None,
            "upcoming": None,
            "procurement_status": "UP storage and intervention services are not connected.",
        }),
        "procurement": procurement_guidance(request.crop),
    }
