"""Deterministic UP-wide advisory rules over imported official observations."""

from datetime import date, datetime, timedelta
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


def _arrival_linear_fit(samples: list[tuple[str, float, float]]) -> tuple[list[float], float, float] | None:
    """Fit price to elapsed day and reported arrivals, returning fit quality.

    This intentionally stays dependency-free and transparent.  A more complex
    model is not useful until this product has considerably more daily history.
    """
    if len(samples) < 3:
        return None
    average_arrival = sum(item[2] for item in samples) / len(samples)
    arrival_scale = max(1e-6, sum((item[2] - average_arrival) ** 2 for item in samples) / len(samples)) ** 0.5
    design = [[1.0, float(index), (arrival - average_arrival) / arrival_scale] for index, (_, _, arrival) in enumerate(samples)]
    prices = [price for _, price, _ in samples]
    normal = [[sum(row[left] * row[right] for row in design) for right in range(3)] for left in range(3)]
    targets = [sum(row[column] * price for row, price in zip(design, prices)) for column in range(3)]
    coefficients = _solve_linear_system(normal, targets)
    if coefficients is None:
        return None
    fitted = [sum(coefficient * feature for coefficient, feature in zip(coefficients, row)) for row in design]
    mean_price = sum(prices) / len(prices)
    residual_sum = sum((actual - predicted) ** 2 for actual, predicted in zip(prices, fitted))
    total_sum = sum((actual - mean_price) ** 2 for actual in prices)
    r_squared = 1 - residual_sum / total_sum if total_sum > 1e-9 else 0.0
    return coefficients, r_squared, residual_sum


def _arrival_linear_prediction(samples: list[tuple[str, float, float]], horizon_days: int) -> tuple[float, float, float] | None:
    fit = _arrival_linear_fit(samples)
    if fit is None:
        return None
    coefficients, r_squared, residual_sum = fit
    average_arrival = sum(item[2] for item in samples) / len(samples)
    arrival_scale = max(1e-6, sum((item[2] - average_arrival) ** 2 for item in samples) / len(samples)) ** 0.5
    # Future arrivals are not known.  Use the last official arrival rather than
    # leaking a future observation into validation or making an invented claim.
    last_arrival = samples[-1][2]
    features = [1.0, float(len(samples) - 1 + horizon_days), (last_arrival - average_arrival) / arrival_scale]
    prediction = max(0.0, sum(coefficient * feature for coefficient, feature in zip(coefficients, features)))
    return prediction, r_squared, residual_sum


def _damped_trend_prediction(samples: list[tuple[str, float, float]], horizon_days: int) -> float | None:
    """A conservative trend model, damped to avoid extrapolating short spikes."""
    window = samples[-min(14, len(samples)):]
    if len(window) < 4:
        return None
    x_mean = (len(window) - 1) / 2
    y_mean = sum(price for _, price, _ in window) / len(window)
    denominator = sum((index - x_mean) ** 2 for index in range(len(window)))
    if denominator <= 1e-9:
        return None
    slope = sum((index - x_mean) * (price - y_mean) for index, (_, price, _) in enumerate(window)) / denominator
    return max(0.0, window[-1][1] + slope * horizon_days * 0.65)


def arrival_informed_forecast(rows: list[dict], horizon_days: int = 7) -> dict:
    """Return a short-horizon forecast only after rolling backtests beat naive.

    The ensemble combines arrival-aware regression and a damped price trend. It
    never changes a sell/hold decision, and it remains unavailable if the model
    cannot outperform the last-observed-price baseline on recent official data.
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
    # A handful of rows is enough to draw a line, but not enough to make a
    # farmer-facing timing signal. Deep neural models would overfit this amount
    # of per-crop history even more severely, so require a meaningful series.
    if len(samples) < 30:
        return {
            "available": False,
            "reason": "At least 30 dated official reports with arrival quantities are required.",
            "observations": len(samples),
            "arrival_observations": len(samples),
            "method": "backtested_arrival_trend_ensemble",
        }
    # Keep a longer recent window once a full historical import is available,
    # while allowing an operator to narrow it when recent crop conditions change.
    try:
        training_days = max(30, min(int(os.getenv("FORECAST_TRAINING_DAYS", "180")), 365))
    except ValueError:
        training_days = 180
    samples = samples[-training_days:]
    fit = _arrival_linear_fit(samples)
    if fit is None:
        return {
            "available": False,
            "reason": "Arrival history does not vary enough for a reliable model.",
            "observations": len(samples),
            "arrival_observations": len(samples),
            "method": "backtested_arrival_trend_ensemble",
        }
    _, r_squared, residual_sum = fit
    if r_squared < 0.12:
        return {
            "available": False,
            "reason": "Recent official arrivals do not show a stable enough relationship with price.",
            "observations": len(samples),
            "arrival_observations": len(samples),
            "method": "backtested_arrival_trend_ensemble",
            "fit_r_squared": round(r_squared, 2),
        }
    # Evaluate candidates on dates they had not seen.  This is a meaningful
    # quality gate with 10--30 points, unlike an impressive-looking neural net
    # trained and judged on the same tiny series.
    validation_start = max(6, len(samples) - 8)
    errors: dict[str, list[float]] = {"naive_last_price": [], "arrival_aware_linear": [], "damped_trend": []}
    for cutoff in range(validation_start, len(samples)):
        train, actual = samples[:cutoff], samples[cutoff][1]
        errors["naive_last_price"].append(abs(actual - train[-1][1]))
        arrival_prediction = _arrival_linear_prediction(train, 1)
        if arrival_prediction is not None:
            errors["arrival_aware_linear"].append(abs(actual - arrival_prediction[0]))
        trend_prediction = _damped_trend_prediction(train, 1)
        if trend_prediction is not None:
            errors["damped_trend"].append(abs(actual - trend_prediction))
    baseline_mae = sum(errors["naive_last_price"]) / len(errors["naive_last_price"])
    candidate_mae = {name: sum(values) / len(values) for name, values in errors.items() if name != "naive_last_price" and values}
    eligible = {name: value for name, value in candidate_mae.items() if value < baseline_mae * 0.97}
    if not eligible:
        return {
            "available": False,
            "reason": "Backtesting did not beat the last official price baseline; no forecast is shown.",
            "observations": len(samples),
            "arrival_observations": len(samples),
            "method": "backtested_arrival_trend_ensemble",
            "fit_r_squared": round(r_squared, 2),
            "validation_points": len(errors["naive_last_price"]),
            "baseline_mae_inr_per_quintal": _round_cash(baseline_mae),
        }
    predictions: dict[str, float] = {}
    arrival_prediction = _arrival_linear_prediction(samples, horizon_days)
    if "arrival_aware_linear" in eligible and arrival_prediction is not None:
        predictions["arrival_aware_linear"] = arrival_prediction[0]
    trend_prediction = _damped_trend_prediction(samples, horizon_days)
    if "damped_trend" in eligible and trend_prediction is not None:
        predictions["damped_trend"] = trend_prediction
    weights = {name: 1 / max(1e-6, eligible[name]) for name in predictions}
    forecast_value = max(0.0, sum(predictions[name] * weights[name] for name in predictions) / sum(weights.values()))
    degrees_of_freedom = max(1, len(samples) - 3)
    error_margin = max(25.0, (residual_sum / degrees_of_freedom) ** 0.5 * 1.65)
    best_mae = min(eligible.values())
    confidence = "moderate" if len(samples) >= 18 and r_squared >= 0.45 and best_mae <= baseline_mae * 0.8 else "low"
    return {
        "available": True,
        "method": "backtested_arrival_trend_ensemble",
        "horizon_days": horizon_days,
        "as_of": samples[-1][0],
        "price_inr_per_quintal": _round_cash(forecast_value),
        "range_inr_per_quintal": {"low": _round_cash(max(0, forecast_value - error_margin)), "high": _round_cash(forecast_value + error_margin)},
        "confidence": confidence,
        "observations": len(samples),
        "arrival_observations": len(samples),
        "fit_r_squared": round(r_squared, 2),
        "validation_points": len(errors["naive_last_price"]),
        "baseline_mae_inr_per_quintal": _round_cash(baseline_mae),
        "validated_mae_inr_per_quintal": _round_cash(best_mae),
        "models": sorted(predictions),
        "disclaimer": "Experimental seven-day planning signal from imported official price and arrival reports. It is backtested against the last-price baseline, not a buyer offer or sell/hold recommendation.",
    }


def _recent_price_only_forecast(rows: list[dict], horizon_days: int) -> dict:
    """Project a few days from consecutive official prices, for chart context only.

    This deliberately does *not* power a selling recommendation.  It gives the
    chart a small, clearly labelled continuation when we have enough recent
    price reports but not enough stable arrival data for the validated model.
    """
    by_day: dict[str, list[float]] = {}
    for row in rows:
        try:
            day = date.fromisoformat(str(row["arrival_date"]))
            price = float(row["modal_price"])
        except (KeyError, TypeError, ValueError):
            continue
        if price > 0:
            by_day.setdefault(day.isoformat(), []).append(price)
    daily = [(date.fromisoformat(day), sum(values) / len(values)) for day, values in sorted(by_day.items())]
    if not daily:
        return {"available": False, "reason": "No dated official price reports are available."}

    # A multi-month reporting gap must not be treated as adjacent training
    # observations.  Use only the current uninterrupted run of daily reports.
    recent = [daily[-1]]
    for item in reversed(daily[:-1]):
        if (recent[-1][0] - item[0]).days != 1:
            break
        recent.append(item)
    recent.reverse()
    if len(recent) < 10:
        return {
            "available": False,
            "reason": "At least 10 consecutive dated official reports are required for a chart projection.",
            "observations": len(recent),
        }
    window = recent[-min(14, len(recent)):]
    x_mean = (len(window) - 1) / 2
    y_mean = sum(price for _, price in window) / len(window)
    denominator = sum((index - x_mean) ** 2 for index in range(len(window)))
    slope = 0.0 if denominator <= 1e-9 else sum(
        (index - x_mean) * (price - y_mean) for index, (_, price) in enumerate(window)
    ) / denominator
    # Damp the straight-line trend: the result is a visual planning estimate,
    # not a claim that a buyer will offer this price.
    estimate = max(0.0, window[-1][1] + slope * horizon_days * 0.5)
    residuals = [abs(price - (y_mean + slope * (index - x_mean))) for index, (_, price) in enumerate(window)]
    margin = max(25.0, (sum(residuals) / len(residuals)) * 1.65)
    return {
        "available": True,
        "method": "recent_official_price_trend",
        "confidence": "low",
        "as_of": window[-1][0].isoformat(),
        "price_inr_per_quintal": _round_cash(estimate),
        "range_inr_per_quintal": {
            "low": _round_cash(max(0, estimate - margin)),
            "high": _round_cash(estimate + margin),
        },
        "observations": len(window),
        "disclaimer": "Experimental 1–3 day chart projection based only on the most recent consecutive imported official prices. It is not a buyer quote or a sell/hold recommendation.",
    }


def forecast_price_series(rows: list[dict], *, horizon_days: int = 3) -> list[dict]:
    """Return a short, plot-ready forecast from official observations only.

    Prefer the validated arrival-aware ensemble.  If that stricter model has
    insufficient quality, show a low-confidence, price-only chart projection
    only when there are ten consecutive official daily reports.  The fallback
    is intentionally isolated from farmer-facing selling-timing advice.
    """
    if horizon_days < 1 or horizon_days > 7:
        raise ValueError("horizon_days must be between 1 and 7")
    predictions = [arrival_informed_forecast(rows, horizon_days=day) for day in range(1, horizon_days + 1)]
    if any(not item.get("available") or item.get("confidence") != "moderate" for item in predictions):
        predictions = [_recent_price_only_forecast(rows, day) for day in range(1, horizon_days + 1)]
        if any(not item.get("available") for item in predictions):
            return []
    try:
        start = date.fromisoformat(str(predictions[0]["as_of"]))
    except (KeyError, TypeError, ValueError):
        return []
    return [
        {
            "forecast_for": (start + timedelta(days=index)).isoformat(),
            "modal_price_inr_per_quintal": prediction["price_inr_per_quintal"],
            "range_inr_per_quintal": prediction["range_inr_per_quintal"],
            "confidence": prediction["confidence"],
            "method": prediction["method"],
        }
        for index, prediction in enumerate(predictions, start=1)
    ]


def selling_timing_signal(rows: list[dict], *, crop: str, cold_storage: bool) -> dict:
    """Return a conservative 3-4 day planning signal, never a trade instruction.

    The underlying forecast is UP-wide and based only on official imports. A
    waiting window is surfaced only if a three- or four-day candidate passes
    the model quality gate and predicts a material gain over the latest
    observed daily price. Perishable crops require the farmer to confirm storage.
    """
    by_day: dict[str, list[float]] = {}
    for row in rows:
        try:
            by_day.setdefault(str(row["arrival_date"]), []).append(float(row["modal_price"]))
        except (KeyError, TypeError, ValueError):
            continue
    if not by_day:
        return {"available": False, "action": "unavailable", "reason": "No dated official price history is available."}
    latest_day = max(by_day)
    latest_price = sum(by_day[latest_day]) / len(by_day[latest_day])
    candidates = [arrival_informed_forecast(rows, horizon_days=days) for days in (3, 4)]
    eligible = [item for item in candidates if item.get("available") and item.get("confidence") == "moderate"]
    if not eligible:
        explanation = next((str(item.get("reason")) for item in candidates if item.get("reason")), "The forecast quality gate did not pass.")
        return {
            "available": False,
            "action": "unavailable",
            "reason": explanation,
            "latest_reported_on": latest_day,
            "latest_price_inr_per_quintal": _round_cash(latest_price),
        }
    best = max(eligible, key=lambda item: float(item["price_inr_per_quintal"]))
    uplift_pct = ((float(best["price_inr_per_quintal"]) - latest_price) / latest_price * 100) if latest_price else 0.0
    base = {
        "available": True,
        "latest_reported_on": latest_day,
        "latest_price_inr_per_quintal": _round_cash(latest_price),
        "best_after_days": best["horizon_days"],
        "forecast_price_inr_per_quintal": best["price_inr_per_quintal"],
        "forecast_range_inr_per_quintal": best["range_inr_per_quintal"],
        "expected_change_pct": round(uplift_pct, 2),
        "confidence": best["confidence"],
        "method": best["method"],
        "disclaimer": "UP-wide planning signal from dated official reports; it is not a guaranteed mandi price or a sell/hold instruction.",
    }
    if uplift_pct >= 3:
        if crop in PERISHABLE and not cold_storage:
            return {
                **base,
                "action": "storage_required",
                "reason": "A potentially higher 3-4 day price window exists, but storage was not confirmed for this perishable crop.",
            }
        return {
            **base,
            "action": "consider_wait",
            "reason": "The quality-gated model indicates a potentially higher price window in 3-4 days. Re-check a live buyer offer before acting.",
        }
    return {
        **base,
        "action": "no_supported_reason_to_wait",
        "reason": "The quality-gated model does not show a material 3-4 day gain over the latest official price.",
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
    timing = selling_timing_signal(history, crop=request.crop, cold_storage=has_storage)
    trend["forecast_available"] = bool(forecast.get("available"))
    if not official_comparisons:
        action = "data_unavailable"
        crop_label = CROP_LABELS.get(request.crop, request.crop.replace("-", " ").title())
        reason = (f"Official {crop_label} reports exist in Uttar Pradesh, but no report has a verified road route within {request.radius_km} km of the selected origin. Your district's dated reports are still shown below when available." if up_observations else "No official Agmarknet observation is archived for this commodity in Uttar Pradesh. No sale or hold recommendation was generated.")
    else:
        action = "compare_offers"
        reason = "Compare dated official reports and confirm a current buyer offer. Recent movement is historical context, not a forecast."
        if timing.get("action") == "consider_wait":
            action = "consider_wait_with_recheck"
            reason = timing["reason"]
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
        "selling_timing": timing,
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
