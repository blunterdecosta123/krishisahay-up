"""Curated UP mandi pins and OSRM route estimates.

The curated APMC pins are from Bhuvan Mandis (via the public Indian facilities
release `agriculture`, retrieved 2026-12-03; the release's source metadata is
at https://huggingface.co/datasets/therajasekhar/india-public-agri-markets.
Its source notes that coordinates may be approximate. Markets without a
matching pin fall back to an explicitly labeled district-center anchor.
"""

from __future__ import annotations

import json
import ssl
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

import certifi

# (longitude, latitude), OpenStreetMap place centroids currently curated for routing.
DISTRICT_CENTERS = {
    "Barabanki": (81.1948375, 26.9274097),
    "Lucknow": (80.9346001, 26.8381),
    "Kannauj": (79.918795, 27.055236),
    "Varanasi": (83.0076292, 25.3356491),
    "Prayagraj": (81.8338005, 25.4381302),
}
# Source coordinates (WGS84) from Bhuvan Mandis. Values are approximate and
# should be field-verified before production transport quotations.
MANDI_PINS = {
    "safdarganj": (81.353691, 26.905432),
    "barabanki": (81.19, 26.94),
    "kannauj": (79.913673, 27.051416),
    "chhibramau": (79.499899, 27.149994),
    "banthara": (80.835114, 26.689989),
    "lucknow": (80.946166, 26.846694),
    "varanasi grain": (82.973914, 25.317645),
    "varanasi f&v": (82.973914, 25.317645),
    "varanasi": (82.973914, 25.317645),
    "pahariya pandeypur": (82.997191, 25.352853),
}
ROUTE_SOURCE = "OSRM driving route · OSM road network"
DISTANCE_BASIS = "Mandi pin where available; otherwise district-center proxy"
_route_cache: dict[tuple[float, float, float, float], tuple[float, float]] = {}
_TLS = ssl.create_default_context(cafile=certifi.where())


def mandi_coordinates(market_name: str) -> tuple[float, float] | None:
    """Match known APMC market names to curated Bhuvan points."""
    name = market_name.casefold().replace("(apmc)", "").replace("apmc", "").strip()
    # Prefer longer names first so e.g. Chhibramau is not reduced to Kannauj.
    for alias in sorted(MANDI_PINS, key=len, reverse=True):
        if alias in name:
            return MANDI_PINS[alias]
    return None


def road_route_coordinates_km(start: tuple[float, float], end: tuple[float, float]) -> float | None:
    """Return road distance in km for (longitude, latitude) coordinate pairs."""
    key = tuple(round(value, 4) for value in (*start, *end))
    cached = _route_cache.get(key)
    if cached and time.monotonic() - cached[0] < 6 * 60 * 60:
        return cached[1]
    coordinates = f"{start[0]},{start[1]};{end[0]},{end[1]}"
    url = "https://router.project-osrm.org/route/v1/driving/" + quote(coordinates, safe=",;.") + "?overview=false&alternatives=false&steps=false"
    request = Request(url, headers={"User-Agent": "KrishiSahay-UP/1.0"})
    try:
        with urlopen(request, timeout=8, context=_TLS) as response:
            payload = json.loads(response.read())
        routes = payload.get("routes", [])
        if payload.get("code") != "Ok" or not routes:
            return None
        distance = round(float(routes[0]["distance"]) / 1000, 1)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    _route_cache[key] = (time.monotonic(), distance)
    return distance


def road_route_km(origin: str, destination: str) -> float | None:
    """Compatibility wrapper using district-center anchors."""
    if origin not in DISTRICT_CENTERS or destination not in DISTRICT_CENTERS:
        return None
    return road_route_coordinates_km(DISTRICT_CENTERS[origin], DISTRICT_CENTERS[destination])
