"""Curated UP mandi pins and OSRM route estimates.

The curated APMC pins are from Bhuvan Mandis (via the public Indian facilities
release `agriculture`, retrieved 2026-12-03; the release's source metadata is
at https://huggingface.co/datasets/therajasekhar/india-public-agri-markets.
Its source notes that coordinates may be approximate. Markets without a
matching pin fall back to an explicitly labeled district-center anchor.
"""

from __future__ import annotations

import json
import math
import os
import ssl
import threading
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

import certifi

try:  # Optional locally; required only when POSTGIS_DATABASE_URL is configured.
    import psycopg
except ImportError:  # pragma: no cover - exercised on deployments without PostGIS
    psycopg = None

# (longitude, latitude), UP district-area centroids used only when a farmer has
# not supplied GPS. The values were extracted from the DataMeet-derived Indian
# district-boundary centroid dataset (2019), retrieved 2026-12-05:
# https://github.com/infenia/indian-district-coordinates
#
# They are deliberately labeled as district-centroid proxies, not farm or mandi
# coordinates. Mandi pins below still take precedence for destination routing.
DISTRICT_CENTERS = {
    "Agra": (78.075959, 27.036618), "Aligarh": (78.065697, 27.926324),
    "Ambedkarnagar": (82.666411, 26.419352), "Amethi": (81.640569, 26.288362),
    "Amroha": (78.33214, 28.812419), "Auraiya": (79.478625, 26.658651),
    "Ayodhya": (81.998012, 26.657372), "Azamgarh": (83.067226, 26.045563),
    "Badaun": (79.040974, 28.077989), "Baghpat": (77.308357, 29.057315),
    "Bahraich": (81.492532, 27.698127), "Ballia": (84.102196, 25.877175),
    "Balrampur": (82.375755, 27.484307), "Banda": (80.557285, 25.470587),
    "Barabanki": (81.33244, 26.937839), "Bareilly": (79.431448, 28.458024),
    "Basti": (82.62625, 26.820657), "Bhadohi(Sant Ravi Nagar)": (82.464186, 25.347567),
    "Bijnor": (78.388523, 29.386101), "Bulandshahar": (78.015142, 28.362178),
    "Chandauli": (83.258387, 25.141869), "Chitrakut": (81.076894, 25.206036),
    "Deoria": (83.834855, 26.425545), "Etah": (78.718288, 27.515903),
    "Etawah": (79.094886, 26.764233), "Farukhabad": (79.459018, 27.431573),
    "Fatehpur": (80.808367, 25.874696), "Firozabad": (78.527417, 27.186801),
    "Gautam Budh Nagar": (77.556434, 28.394058), "Ghaziabad": (77.475842, 28.767767),
    "Ghazipur": (83.555349, 25.623803), "Gonda": (82.024892, 27.083218),
    "Gorakhpur": (83.358825, 26.655395), "Hamirpur": (79.865367, 25.750927),
    "Hardoi": (80.161315, 27.330088), "Hathras": (78.164689, 27.581254),
    "Jalaun (Orai)": (79.386573, 26.091102), "Jaunpur": (82.575232, 25.745551),
    "Jhansi": (78.950327, 25.508294), "Kannauj": (79.68727, 27.013755),
    "Kanpur": (80.208857, 26.391629), "Kanpur Dehat": (79.853063, 26.440471),
    "Kasganj": (78.845874, 27.773364), "Kaushambi": (81.414816, 25.498237),
    "Khiri (Lakhimpur)": (80.6669, 28.120699), "Kushinagar": (83.93383, 26.861432),
    "Lakhimpur": (80.6669, 28.120699), "Lalitpur": (78.56164, 24.654134),
    "Lucknow": (80.90523, 26.841994), "Maharajganj": (83.530328, 27.20071),
    "Mahoba": (79.72605, 25.363203), "Mainpuri": (79.051859, 27.182309),
    "Mathura": (77.626142, 27.597803), "Mau(Maunathbhanjan)": (83.562014, 26.047597),
    "Meerut": (77.78247, 29.035398), "Mirzapur": (82.608227, 24.986654),
    "Muzaffarnagar": (77.725628, 29.415508), "Pillibhit": (79.994915, 28.530607),
    "Pratapgarh": (81.829044, 25.872822), "Prayagraj": (81.960442, 25.304176),
    "Raebarelli": (81.134556, 26.226046), "Rampur": (79.115806, 28.810489),
    "Saharanpur": (77.546005, 29.950856), "Sambhal": (78.551997, 28.455998),
    "Sant Kabir Nagar": (83.027066, 26.77672), "Shahjahanpur": (79.82124, 27.950546),
    "Shamli": (77.282469, 29.500639), "Shravasti": (81.903875, 27.717954),
    "Siddharth Nagar": (82.873484, 27.270051), "Sitapur": (80.85222, 27.516819),
    "Sonbhadra": (83.051668, 24.408873), "Unnao": (80.560594, 26.609488),
    "Varanasi": (82.913663, 25.388331),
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
DISTANCE_BASIS = "Mandi pin where available; otherwise UP district-centroid proxy"
_route_cache: dict[tuple[float, float, float, float], tuple[float, float]] = {}
_TLS = ssl.create_default_context(cafile=certifi.where())
_spatial_lock = threading.Lock()
_spatial_initialized = False
_spatial_error: str | None = None
_spatial_retry_after = 0.0
_postgis_district_centers: dict[str, tuple[float, float]] = {}
_postgis_district_names: dict[str, str] = {}
_postgis_mandi_pins: dict[str, tuple[float, float]] = {}
_spatial_warmup_started = False


def _postgis_dsn() -> str:
    return os.getenv("POSTGIS_DATABASE_URL", "").strip()


def _normalise_mandi_name(name: str) -> str:
    return name.casefold().replace("(apmc)", "").replace("apmc", "").strip()


def _initialize_postgis() -> bool:
    """Create and seed the optional spatial reference layer once per process.

    Routing continues with the reviewed in-repository points if a managed
    PostGIS database is not configured or is temporarily unavailable.  This
    keeps an infrastructure outage from changing an advisory into a failure.
    """
    global _spatial_initialized, _spatial_error, _spatial_retry_after
    global _postgis_district_centers, _postgis_district_names, _postgis_mandi_pins
    dsn = _postgis_dsn()
    if not dsn:
        return False
    if _spatial_initialized:
        return True
    if time.monotonic() < _spatial_retry_after:
        return False
    if psycopg is None:
        _spatial_error = "PostGIS driver is unavailable"
        return False
    with _spatial_lock:
        if _spatial_initialized:
            return True
        try:
            with psycopg.connect(dsn, connect_timeout=4) as connection:
                with connection.cursor() as cursor:
                    cursor.execute("CREATE EXTENSION IF NOT EXISTS postgis")
                    cursor.execute(
                        """
                        CREATE TABLE IF NOT EXISTS up_district_centers (
                            district_name TEXT PRIMARY KEY,
                            geom geometry(Point, 4326) NOT NULL,
                            source TEXT NOT NULL,
                            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                        )
                        """
                    )
                    cursor.execute(
                        """
                        CREATE TABLE IF NOT EXISTS up_mandi_locations (
                            mandi_key TEXT PRIMARY KEY,
                            display_name TEXT NOT NULL,
                            geom geometry(Point, 4326) NOT NULL,
                            source TEXT NOT NULL,
                            verified_at DATE,
                            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                        )
                        """
                    )
                    cursor.execute("CREATE INDEX IF NOT EXISTS up_district_centers_geom_idx ON up_district_centers USING GIST (geom)")
                    cursor.execute("CREATE INDEX IF NOT EXISTS up_mandi_locations_geom_idx ON up_mandi_locations USING GIST (geom)")
                    for district, (longitude, latitude) in DISTRICT_CENTERS.items():
                        cursor.execute(
                            """
                            INSERT INTO up_district_centers (district_name, geom, source)
                            VALUES (%s, ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s)
                            ON CONFLICT (district_name) DO NOTHING
                            """,
                            (district, longitude, latitude, "DataMeet-derived district centroid (2019)"),
                        )
                    for alias, (longitude, latitude) in MANDI_PINS.items():
                        cursor.execute(
                            """
                            INSERT INTO up_mandi_locations (mandi_key, display_name, geom, source)
                            VALUES (%s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s)
                            ON CONFLICT (mandi_key) DO NOTHING
                            """,
                            (alias, alias.title(), longitude, latitude, "Bhuvan / NRSC approximate mandi pin"),
                        )
                    # Read the small reference layers once.  Advisory requests
                    # can consider hundreds of reports; opening a Postgres
                    # connection for every row would block a single-worker
                    # service long enough for platform health checks to fail.
                    cursor.execute("SELECT district_name, ST_X(geom), ST_Y(geom) FROM up_district_centers")
                    _postgis_district_centers = {}
                    _postgis_district_names = {}
                    for name, longitude, latitude in cursor.fetchall():
                        key = str(name).casefold()
                        _postgis_district_centers[key] = (float(longitude), float(latitude))
                        _postgis_district_names[key] = str(name)
                    cursor.execute("SELECT mandi_key, ST_X(geom), ST_Y(geom) FROM up_mandi_locations")
                    _postgis_mandi_pins = {
                        str(name).casefold(): (float(longitude), float(latitude))
                        for name, longitude, latitude in cursor.fetchall()
                    }
            _spatial_initialized = True
            _spatial_error = None
            return True
        except Exception as exc:  # Do not disclose hostnames or credentials in an API response.
            _spatial_error = f"Spatial database unavailable ({type(exc).__name__})"
            _spatial_retry_after = time.monotonic() + 60
            return False


def start_spatial_warmup() -> None:
    """Initialize PostGIS in the background without delaying farmer channels."""
    global _spatial_warmup_started
    if not _postgis_dsn() or _spatial_initialized or _spatial_warmup_started:
        return
    with _spatial_lock:
        if _spatial_initialized or _spatial_warmup_started:
            return
        _spatial_warmup_started = True
    threading.Thread(target=_initialize_postgis, name="postgis-warmup", daemon=True).start()


def spatial_status(*, initialize: bool = True) -> dict[str, object]:
    """Safe deployment status for the optional PostGIS spatial layer."""
    configured = bool(_postgis_dsn())
    available = _initialize_postgis() if configured and initialize else _spatial_initialized
    return {
        "configured": configured,
        "available": available,
        "storage": "postgis" if available else ("postgis_pending" if configured else "curated_fallback"),
        "fallback": "Reviewed mandi pins and UP district-centroid proxies",
        "detail": None if available else (_spatial_error or ("PostGIS initialization is deferred until a spatial request" if configured else "POSTGIS_DATABASE_URL is not configured")),
    }


def district_coordinates(district: str) -> tuple[float, float] | None:
    """Prefer an operator-maintained PostGIS point, then the reviewed fallback."""
    start_spatial_warmup()
    if _spatial_initialized:
        point = _postgis_district_centers.get(district.casefold())
        if point:
            return point
    return DISTRICT_CENTERS.get(district)


def nearest_district(latitude: float, longitude: float) -> tuple[str, float] | None:
    best: tuple[str, float] | None = None
    lat1 = math.radians(latitude)
    for district in DISTRICT_CENTERS:
        point = district_coordinates(district)
        if not point:
            continue
        lon2, lat2 = point
        lat2_rad = math.radians(lat2)
        dlat = lat2_rad - lat1
        dlon = math.radians(lon2 - longitude)
        haversine = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2_rad) * math.sin(dlon / 2) ** 2
        distance_km = 6371.0 * 2 * math.asin(math.sqrt(min(1.0, haversine)))
        if best is None or distance_km < best[1]:
            best = (district, distance_km)
    return best


def mandi_coordinates(market_name: str) -> tuple[float, float] | None:
    """Match official market text to a PostGIS point or a reviewed Bhuvan pin."""
    name = _normalise_mandi_name(market_name)
    start_spatial_warmup()
    if _spatial_initialized:
        for alias in sorted(_postgis_mandi_pins, key=len, reverse=True):
            if alias in name:
                return _postgis_mandi_pins[alias]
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
