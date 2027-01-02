import json
import math
import os
import re
from datetime import datetime, timezone
import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLEET_PATH = os.path.join(BASE_DIR, "data", "fleet.json")
AGENDA_PATH = os.path.join(BASE_DIR, "data", "agenda.json")
VENUES_PATH = os.path.join(BASE_DIR, "data", "venues.json")
CRISIS_CONTEXT_PATH = os.path.join(BASE_DIR, "data", "crisis_context.json")
LAST_SEEN_PATH = os.path.join(BASE_DIR, "data", "last_seen.json")
HISTORY_PATH = os.path.join(BASE_DIR, "data", "history.json")
STATE_PATH = os.path.join(BASE_DIR, "data", "state.json")
BASELINE_PATH = os.path.join(BASE_DIR, "data", "baseline.json")
FLIGHT_SESSIONS_PATH = os.path.join(BASE_DIR, "data", "flight_sessions.json")

ADSB_TELEMETRY_FIELDS = (
    "gs",
    "tas",
    "ias",
    "mach",
    "wd",
    "ws",
    "oat",
    "alt_baro",
    "alt_geom",
    "baro_rate",
    "geom_rate",
    "nav_altitude_mcp",
    "nav_heading",
    "nav_qnh",
    "track",
    "true_heading",
    "mag_heading",
    "squawk",
    "emergency",
    "category",
    "dbFlags",
    "rssi",
    "seen",
    "nic",
    "nac_p",
    "sil",
)
FLIGHT_SESSION_FIELDS = (
    "takeoff_time",
    "takeoff_type",
    "flight_duration_min",
    "origin_lat",
    "origin_lon",
)

# Radios de detección (km)
EVENT_RADIUS_KM = 150.0        # Proximidad a un evento de agenda.json
ANOMALY_RADIUS_KM = 100.0      # Convergencia de 2+ países sin evento público
NEUTRAL_HUB_RADIUS_KM = 65.0   # Proximidad a un hub neutral clásico de mediación

# Persistencia de aeronaves estacionadas y trazas
PARKED_MAX_AGE_HOURS = 36.0
PARKED_APPROACH_ALT_FT = 10000
TRAIL_MAX_POINTS = 8
TRAIL_MIN_MOVE_KM = 0.5
BASELINE_MAX_AGE_DAYS = 90
BASELINE_VISIT_GAP_HOURS = 12.0

# Historial de alertas
HISTORY_MAX_DAYS = 30.0
HISTORY_MAX_ENTRIES = 200
HISTORY_DEDUPE_HOURS = 6.0
HISTORY_STATE_LIMIT = 30

# Hubs neutrales históricos de diplomacia discreta / backchannels
NEUTRAL_HUBS = [
    {"name": "Geneva", "country_code": "CH", "lat": 46.2381, "lon": 6.1090},
    {"name": "Zurich", "country_code": "CH", "lat": 47.3769, "lon": 8.5417},
    {"name": "Bern", "country_code": "CH", "lat": 46.9480, "lon": 7.4474},
    {"name": "Vienna", "country_code": "AT", "lat": 48.1103, "lon": 16.5697},
    {"name": "Muscat", "country_code": "OM", "lat": 23.5933, "lon": 58.2844},
    {"name": "Doha", "country_code": "QA", "lat": 25.2731, "lon": 51.6081},
    {"name": "Ankara", "country_code": "TR", "lat": 40.1281, "lon": 32.9951},
    {"name": "Helsinki", "country_code": "FI", "lat": 60.1699, "lon": 24.9384},
    {"name": "Singapore", "country_code": "SG", "lat": 1.3521, "lon": 103.8198},
]

HOST_HUB_RADIUS_KM = 100.0
EU_COUNTRY_CODES = {
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE",
    "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL", "PL", "PT",
    "RO", "SK", "SI", "ES", "SE",
}


def haversine(lat1, lon1, lat2, lon2):
    """Calcula la distancia en km entre dos coordenadas geográficas."""
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlon / 2) ** 2
    )
    a = min(1.0, max(0.0, a))
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def calculate_bearing(lat1, lon1, lat2, lon2):
    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)
    dlon_rad = math.radians(lon2 - lon1)
    y = math.sin(dlon_rad) * math.cos(lat2_rad)
    x = (
        math.cos(lat1_rad) * math.sin(lat2_rad)
        - math.sin(lat1_rad) * math.cos(lat2_rad) * math.cos(dlon_rad)
    )
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def angle_diff(a, b):
    return abs((a - b + 180) % 360 - 180)


def detect_approaching_hub(aircraft):
    lat = aircraft.get("lat")
    lon = aircraft.get("lon")
    track = aircraft.get("track")
    vertical_rate = aircraft.get("baro_rate")
    if not isinstance(vertical_rate, (int, float)):
        vertical_rate = aircraft.get("geom_rate")

    if (
        not isinstance(lat, (int, float))
        or not isinstance(lon, (int, float))
        or not isinstance(track, (int, float))
        or not isinstance(vertical_rate, (int, float))
        or not all(math.isfinite(value) for value in (lat, lon, track, vertical_rate))
        or vertical_rate >= -300
    ):
        return None

    closest = None
    for hub in NEUTRAL_HUBS:
        distance = haversine(lat, lon, hub["lat"], hub["lon"])
        if distance >= 350:
            continue
        bearing = calculate_bearing(lat, lon, hub["lat"], hub["lon"])
        if angle_diff(track, bearing) > 25:
            continue
        if closest is None or distance < closest["distance_km"]:
            closest = {"name": hub["name"], "distance_km": distance}

    if closest is None:
        return None

    ground_speed = aircraft.get("gs")
    eta_min = None
    if isinstance(ground_speed, (int, float)) and ground_speed > 0:
        eta_min = round((closest["distance_km"] / (ground_speed * 1.852)) * 60, 1)

    return {
        "approaching_hub": closest["name"],
        "approaching_hub_dist_km": round(closest["distance_km"], 1),
        "approaching_hub_eta_min": eta_min,
    }


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[WARN] No se pudo leer {path}: {e}")
        return default


def load_host_venues(path=None):
    path = path or VENUES_PATH
    with open(path, "r", encoding="utf-8") as file:
        catalog = json.load(file)
    if (
        not isinstance(catalog, dict)
        or catalog.get("schema_version") != 1
        or not isinstance(catalog.get("venues"), list)
    ):
        raise ValueError(f"Invalid venue catalog format: {path}")

    venues = {}
    required = ("name", "venue_type", "lat", "lon", "radius_km", "airports", "hosts")
    for venue in catalog["venues"]:
        if not isinstance(venue, dict) or any(key not in venue for key in required):
            raise ValueError(f"Venue is missing required fields: {path}")
        if (
            not isinstance(venue["name"], str)
            or not venue["name"].strip()
            or not isinstance(venue["venue_type"], str)
            or not venue["venue_type"].strip()
            or not isinstance(venue["lat"], (int, float))
            or not isinstance(venue["lon"], (int, float))
            or not math.isfinite(venue["lat"])
            or not math.isfinite(venue["lon"])
            or not -90 <= venue["lat"] <= 90
            or not -180 <= venue["lon"] <= 180
            or not isinstance(venue["radius_km"], (int, float))
            or not math.isfinite(venue["radius_km"])
            or venue["radius_km"] <= 0
            or not isinstance(venue["airports"], list)
            or not venue["airports"]
            or not all(isinstance(code, str) and code for code in venue["airports"])
            or not isinstance(venue["hosts"], list)
            or not venue["hosts"]
            or not all(isinstance(host, str) and host for host in venue["hosts"])
        ):
            raise ValueError(f"Venue has invalid fields: {venue.get('name', '<unknown>')}")
        name = venue["name"].strip()
        if name in venues:
            raise ValueError(f"Duplicate venue name in catalog: {name}")
        venues[name] = {**venue, "name": name}
    return venues


HOST_HUBS = load_host_venues()


def parse_iso_utc(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def telemetry_snapshot(source):
    return {field: source.get(field) for field in ADSB_TELEMETRY_FIELDS}


def flight_session_snapshot(source):
    return {field: source.get(field) for field in FLIGHT_SESSION_FIELDS}


def update_flight_sessions(sessions, flights, now, now_iso):
    session_map = {
        str(icao24).lower(): dict(session)
        for icao24, session in (sessions or {}).items()
        if isinstance(session, dict)
    }
    seen_icao24s = set()
    max_gap = 30 * 60

    for flight in flights:
        icao24 = flight["icao24"].lower()
        seen_icao24s.add(icao24)
        previous = session_map.get(icao24, {})
        previous_seen = parse_iso_utc(previous.get("last_seen_at"))
        elapsed = (now - previous_seen).total_seconds() if previous_seen else None
        recent_previous = elapsed is not None and 0 <= elapsed <= max_gap
        on_ground = flight.get("alt_baro") == "ground" or flight.get("on_ground") is True

        if on_ground:
            session = dict(previous)
            session.update(
                {
                    "icao24": icao24,
                    "active": False,
                    "last_status": "ground",
                    "last_seen_at": now_iso,
                    "closed_at": now_iso,
                }
            )
            session_map[icao24] = session
            flight.update({field: None for field in FLIGHT_SESSION_FIELDS})
            continue

        continuing = (
            previous.get("active") is True
            and previous.get("last_status") == "airborne"
            and recent_previous
        )
        confirmed_takeoff = previous.get("last_status") == "ground" and recent_previous
        if continuing:
            takeoff_time = previous.get("takeoff_time")
            takeoff_type = previous.get("takeoff_type")
            origin_lat = previous.get("origin_lat")
            origin_lon = previous.get("origin_lon")
        else:
            takeoff_time = now_iso
            takeoff_type = "confirmed" if confirmed_takeoff else "first_seen_airborne"
            origin_lat = flight.get("lat")
            origin_lon = flight.get("lon")

        takeoff_dt = parse_iso_utc(takeoff_time)
        duration_min = (
            round(max(0.0, (now - takeoff_dt).total_seconds() / 60.0), 1)
            if takeoff_dt
            else None
        )
        session_map[icao24] = {
            **previous,
            "icao24": icao24,
            "takeoff_time": takeoff_time,
            "takeoff_type": takeoff_type,
            "origin_lat": origin_lat,
            "origin_lon": origin_lon,
            "active": True,
            "last_status": "airborne",
            "last_seen_at": now_iso,
        }
        flight.update(
            {
                "takeoff_time": takeoff_time,
                "takeoff_type": takeoff_type,
                "flight_duration_min": duration_min,
                "origin_lat": origin_lat,
                "origin_lon": origin_lon,
            }
        )

    for icao24, session in session_map.items():
        if icao24 in seen_icao24s or session.get("active") is not True:
            continue
        last_seen = parse_iso_utc(session.get("last_seen_at"))
        if last_seen is None or (now - last_seen).total_seconds() > max_gap:
            session["active"] = False
            session["closed_at"] = now_iso

    return session_map


def fetch_aircraft_positions(icao_list):
    """Consulta ADSB.lol (ODbL 1.0) en lotes de 25 códigos ICAO24."""
    results = []
    batch_size = 25

    for i in range(0, len(icao_list), batch_size):
        batch = icao_list[i : i + batch_size]
        joined = ",".join(batch)
        url = f"https://api.adsb.lol/v2/icao/{joined}"

        try:
            resp = requests.get(url, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            results.extend(data.get("ac", []))
        except Exception as e:
            print(f"[ERROR] No se pudo consultar lote en ADSB.lol: {e}")

    return results


def get_active_events(agenda, now=None):
    """Filtra los eventos cuya ventana de fechas incluye el momento actual."""
    now = now or datetime.now(timezone.utc)
    active = []
    for ev in agenda:
        start = parse_iso_utc(ev.get("date_start"))
        end = parse_iso_utc(ev.get("date_end"))
        if start and end and start <= now <= end:
            active.append(ev)
    return active


def find_matched_event_ids(lat, lon, active_events):
    return [
        ev["id"]
        for ev in active_events
        if haversine(lat, lon, ev["lat"], ev["lon"]) <= EVENT_RADIUS_KM
    ]


def find_neutral_hub(lat, lon):
    """Devuelve el hub neutral más cercano dentro de NEUTRAL_HUB_RADIUS_KM, o None."""
    nearest = None
    nearest_dist = float("inf")
    for hub in NEUTRAL_HUBS:
        dist = haversine(lat, lon, hub["lat"], hub["lon"])
        if dist <= NEUTRAL_HUB_RADIUS_KM and dist < nearest_dist:
            nearest = hub
            nearest_dist = dist
    return nearest


def find_host_hub(lat, lon, approaching_hub=None):
    approach_name = str(approaching_hub or "").strip().casefold()
    if approach_name:
        for name, hub in HOST_HUBS.items():
            if approach_name == name.casefold() or approach_name in {
                airport.casefold() for airport in hub["airports"]
            }:
                distance = (
                    haversine(lat, lon, hub["lat"], hub["lon"])
                    if isinstance(lat, (int, float)) and isinstance(lon, (int, float))
                    else None
                )
                return {"name": name, **hub, "distance_km": distance}

    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None

    nearest = None
    for name, hub in HOST_HUBS.items():
        distance = haversine(lat, lon, hub["lat"], hub["lon"])
        radius_km = hub.get("radius_km", HOST_HUB_RADIUS_KM)
        if distance < radius_km and (
            nearest is None or distance < nearest["distance_km"]
        ):
            nearest = {"name": name, **hub, "distance_km": distance}
    return nearest


def update_hub_baseline(baseline, flights, now, now_iso):
    baseline = baseline if isinstance(baseline, dict) else {}

    max_age_seconds = BASELINE_MAX_AGE_DAYS * 24 * 60 * 60
    visit_gap_seconds = BASELINE_VISIT_GAP_HOURS * 60 * 60
    for icao, hubs in list(baseline.items()):
        if not isinstance(hubs, dict):
            del baseline[icao]
            continue
        for hub_name, record in list(hubs.items()):
            last_seen = parse_iso_utc(record.get("last_seen") if isinstance(record, dict) else None)
            age_seconds = (now - last_seen).total_seconds() if last_seen else None
            if (
                age_seconds is None
                or age_seconds < 0
                or age_seconds > max_age_seconds
            ):
                del hubs[hub_name]
        if not hubs:
            del baseline[icao]

    for flight in flights:
        flight["novel_hub"] = False
        host_hub = find_host_hub(
            flight.get("lat"),
            flight.get("lon"),
            flight.get("approaching_hub"),
        )
        hub_name = host_hub["name"] if host_hub else flight.get("approaching_hub")
        if not hub_name:
            hub = find_neutral_hub(flight.get("lat"), flight.get("lon"))
            hub_name = hub["name"] if hub else None
        if not hub_name:
            continue

        icao = flight["icao24"].lower()
        aircraft_baseline = baseline.setdefault(icao, {})
        previous = aircraft_baseline.get(hub_name, {})
        previous_seen = parse_iso_utc(previous.get("last_seen"))
        count = previous.get("count", 0)
        elapsed = (now - previous_seen).total_seconds() if previous_seen else None
        valid_previous = (
            elapsed is not None
            and 0 <= elapsed <= max_age_seconds
            and type(count) is int
            and count >= 1
        )
        if not valid_previous:
            count = 0
        same_visit = valid_previous and elapsed <= visit_gap_seconds
        if not same_visit:
            count += 1
        aircraft_baseline[hub_name] = {"count": count, "last_seen": now_iso}
        flight["novel_hub"] = count <= 2
        flight["baseline_hub"] = hub_name
        if flight["novel_hub"]:
            flight["severity"] = "HIGH"
        else:
            flight.pop("severity", None)

    return baseline


def is_emergency_squawk(squawk):
    try:
        code = str(int(squawk)) if float(squawk).is_integer() else str(squawk).strip()
    except (TypeError, ValueError):
        code = str(squawk).strip() if squawk is not None else ""
    return code in {"7500", "7600", "7700"}


def match_crisis_context(countries, crisis_context, hub=None):
    """Cruza los países del clúster con pares y hotspots de crisis_context.json."""
    if not crisis_context:
        return None

    country_set = set(countries)

    # 1) Prioridad máxima: par directo de países co-mencionado en titulares de crisis
    best_pair = None
    for entry in crisis_context.get("active_country_pairs", []):
        pair = entry.get("pair", [])
        if len(pair) == 2 and pair[0] in country_set and pair[1] in country_set:
            if best_pair is None or entry.get("score", 0) > best_pair.get("score", 0):
                best_pair = entry

    if best_pair:
        p = best_pair["pair"]
        reason = (
            f"Active crisis pair ({p[0]}–{p[1]}) in OSINT news feed"
            + (f" converging near neutral hub {hub['name']}" if hub else "")
            + f": \"{best_pair.get('title', '')}\""
        )
        return {
            "kind": "country_pair",
            "context_reason": reason,
            "context_headline": best_pair.get("title"),
            "source_url": best_pair.get("source_url"),
            "context_score": best_pair.get("score"),
            "corroboration_count": best_pair.get("corroboration_count", 0),
            "matched_crisis_pair": p,
            "matched_crisis_countries": sorted(p),
        }

    # 2) Coincidencia por hotspots (2+ países en tensión, o 1+ en un hub neutral)
    hotspots_by_cc = {
        h["country_code"]: h
        for h in crisis_context.get("hotspots", [])
        if h.get("country_code")
    }
    overlapping = [hotspots_by_cc[cc] for cc in countries if cc in hotspots_by_cc]
    overlapping.sort(key=lambda h: h.get("score", 0), reverse=True)

    if len(overlapping) >= 2 or (hub and len(overlapping) >= 1):
        top = overlapping[0]
        matched_ccs = sorted(h["country_code"] for h in overlapping)
        reason = (
            f"Crisis hotspot actor(s) ({', '.join(matched_ccs)})"
            + (f" converging near neutral hub {hub['name']}" if hub else " converging with no public summit")
            + (f": \"{top.get('sample_title', '')}\"" if top.get("sample_title") else "")
        )
        return {
            "kind": "hotspot",
            "context_reason": reason,
            "context_headline": top.get("sample_title"),
            "source_url": top.get("sample_url"),
            "context_score": top.get("score"),
            "corroboration_count": top.get("corroboration_count", 0),
            "matched_crisis_countries": matched_ccs,
        }

    return None


def parse_context_timestamp(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def find_recent_official_statement(countries, crisis_context, now=None):
    now = now or datetime.now(timezone.utc)
    country_set = set(countries)
    recent = []
    for statement in crisis_context.get("official_statements", []):
        if statement.get("source_type") != "official_statement":
            continue
        if not country_set.intersection(statement.get("countries", [])):
            continue
        published_at = parse_context_timestamp(statement.get("published_at"))
        if published_at and 0 <= (now - published_at).total_seconds() <= 48 * 60 * 60:
            recent.append((published_at, statement))
    return max(recent, key=lambda match: match[0])[1] if recent else None


def increase_severity(severity):
    severity_order = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    severity = (severity or "LOW").upper()
    if severity not in severity_order:
        return severity
    return severity_order[min(severity_order.index(severity) + 1, len(severity_order) - 1)]


def apply_official_status(alert, countries, crisis_context, now=None):
    iso2_countries = [
        country for country in countries
        if isinstance(country, str) and len(country) == 2
    ]
    statement = find_recent_official_statement(iso2_countries, crisis_context or {}, now=now)
    if statement:
        alert["official_status"] = "public_confirmed"
        alert["official_statement_status"] = "recent"
        alert["official_statement"] = statement
        alert["official_statement_url"] = statement.get("source_url")
        return statement

    alert["official_status"] = "official_silence_48h"
    alert["official_statement_status"] = "silent_48h"
    alert["severity"] = increase_severity(alert.get("severity"))
    return None


def apply_novel_hub(alert, flights):
    novel_flight = next((flight for flight in flights if flight.get("novel_hub")), None)
    alert["novel_hub"] = novel_flight is not None
    if novel_flight:
        alert["novel_hub_name"] = novel_flight.get("baseline_hub")
        alert["severity"] = increase_severity(alert.get("severity"))


def detect_unannounced_host_visits(flights, crisis_context=None, baseline=None, now=None):
    now = now or datetime.now(timezone.utc)
    crisis_context = crisis_context or {}
    baseline = baseline or {}
    hot_pairs = {}
    for entry in crisis_context.get("active_country_pairs", []):
        pair = entry.get("pair", [])
        if (
            isinstance(pair, (list, tuple))
            and len(pair) == 2
            and all(isinstance(country, str) for country in pair)
        ):
            hot_pairs[frozenset(country.upper() for country in pair)] = entry

    alerts = []
    for flight in flights:
        country_code = flight.get("country_code")
        if not isinstance(country_code, str) or len(country_code) != 2:
            continue
        country_code = country_code.upper()
        hub = find_host_hub(
            flight.get("lat"),
            flight.get("lon"),
            flight.get("approaching_hub"),
        )
        if not hub:
            continue

        hosts = [host.upper() for host in hub["hosts"]]
        if country_code in hosts:
            continue

        virtual_pairs = [
            [country_code, host]
            for host in hosts
            if country_code != host
        ]
        matching_hot_pairs = [
            (pair, hot_pairs[frozenset(pair)])
            for pair in virtual_pairs
            if frozenset(pair) in hot_pairs
        ]
        hot_match = max(
            matching_hot_pairs,
            key=lambda match: match[1].get("score", 0) or 0,
            default=None,
        )
        is_hot_pair = hot_match is not None

        statements_countries = [country_code, *hosts]
        official_statement = find_recent_official_statement(
            statements_countries,
            crisis_context,
            now=now,
        )
        official_silence = official_statement is None
        if not official_silence:
            continue

        icao24 = (flight.get("icao24") or "").lower()
        aircraft_baseline = baseline.get(icao24)
        if not isinstance(aircraft_baseline, dict):
            aircraft_baseline = {}
        hub_baseline = aircraft_baseline.get(hub["name"], {})
        if not isinstance(hub_baseline, dict):
            hub_baseline = {}
        baseline_seen = parse_context_timestamp(hub_baseline.get("last_seen"))
        count = hub_baseline.get("count")
        recent_baseline = bool(
            baseline_seen
            and 0
            <= (now - baseline_seen).total_seconds()
            <= BASELINE_MAX_AGE_DAYS * 24 * 60 * 60
        )
        novel_hub = (
            type(count) is int
            and 1 <= count <= 2
            and recent_baseline
        )
        non_eu_brussels = (
            hub["name"] == "Brussels"
            and country_code not in EU_COUNTRY_CODES
        )
        if not (is_hot_pair or novel_hub or non_eu_brussels):
            continue

        virtual_pair = hot_match[0] if hot_match else virtual_pairs[0]
        host_code = virtual_pair[1]
        country_name = flight.get("country") or country_code
        hub_slug = re.sub(r"[^a-z0-9]+", "-", hub["name"].lower()).strip("-")
        alert = {
            "id": f"unannounced-host-visit-{icao24}-{hub_slug}",
            "type": "unannounced_host_visit",
            "severity": "HIGH" if is_hot_pair or novel_hub else "MEDIUM",
            "title": (
                f"Posible visita no anunciada de {country_name} "
                f"a sede de {host_code}"
            ),
            "city": hub["name"],
            "host_hub": hub["name"],
            "host_codes": hosts,
            "host_airports": hub["airports"],
            "virtual_pair": virtual_pair,
            "virtual_pairs": virtual_pairs,
            "is_hot_pair": is_hot_pair,
            "official_silence_48h": True,
            "official_status": "official_silence_48h",
            "official_statement_status": "silent_48h",
            "icao24_list": [icao24],
            "aircraft_count": 1,
            "parked_count": 0,
            "countries": [country_code],
            "country_code": country_code,
            "lat": flight.get("lat", hub["lat"]),
            "lon": flight.get("lon", hub["lon"]),
            "distance_km": round(hub["distance_km"], 1) if hub["distance_km"] is not None else None,
            "novel_hub": novel_hub,
            "baseline_hub": hub["name"],
            "matched_crisis_pair": virtual_pair if is_hot_pair else None,
            "context_score": hot_match[1].get("score") if hot_match else None,
            "context_headline": hot_match[1].get("title") if hot_match else None,
            "source_url": hot_match[1].get("source_url") if hot_match else None,
            "corroboration_count": (
                hot_match[1].get("corroboration_count", 0) if hot_match else 0
            ),
        }
        alerts.append(alert)

    return alerts


def detect_anomalies(flights, crisis_context=None, now=None):
    """Detecta 2+ aeronaves (en vivo o PARKED) de distintos países a menos de ANOMALY_RADIUS_KM sin evento."""
    unmatched = [f for f in flights if not f.get("matched_events")]
    alerts = []
    visited = set()
    clustered_icao24s = set()

    for i, f1 in enumerate(unmatched):
        if i in visited:
            continue
        cluster = [f1]
        for j, f2 in enumerate(unmatched):
            if i != j and j not in visited:
                dist = haversine(f1["lat"], f1["lon"], f2["lat"], f2["lon"])
                share_neutral_hub = bool(
                    f1.get("approaching_hub")
                    and f1.get("approaching_hub") == f2.get("approaching_hub")
                )
                if dist > ANOMALY_RADIUS_KM:
                    if not share_neutral_hub:
                        hub1 = find_neutral_hub(f1["lat"], f1["lon"])
                        hub2 = find_neutral_hub(f2["lat"], f2["lon"])
                        share_neutral_hub = bool(
                            hub1 and hub2 and hub1["name"] == hub2["name"]
                        )
                if dist <= ANOMALY_RADIUS_KM or share_neutral_hub:
                    cluster.append(f2)
                    visited.add(j)

        distinct_countries = sorted(list({c["country_code"] for c in cluster}))
        mid_lat = round(sum(c["lat"] for c in cluster) / len(cluster), 4)
        mid_lon = round(sum(c["lon"] for c in cluster) / len(cluster), 4)
        hub = find_neutral_hub(mid_lat, mid_lon)
        if len(distinct_countries) >= 2 or (len(cluster) >= 2 and hub):
            visited.add(i)
            clustered_icao24s.update(c["icao24"].lower() for c in cluster)
            crisis_hit = match_crisis_context(distinct_countries, crisis_context, hub=hub)
            multi_country_crisis = bool(
                crisis_hit and len(crisis_hit.get("matched_crisis_countries", [])) >= 2
            )
            approaching_hub = next(
                (c.get("approaching_hub") for c in cluster if c.get("approaching_hub")),
                None,
            )
            official_context = bool(hub or approaching_hub)
            official_statement = (
                find_recent_official_statement(distinct_countries, crisis_context, now=now)
                if official_context
                else None
            )
            parked_count = sum(1 for c in cluster if c.get("status") == "PARKED")

            note_parts = (
                f"{len(cluster)} official aircraft from {len(distinct_countries)} countries "
                f"within {int(ANOMALY_RADIUS_KM)} km with no public summit in agenda.json"
            )
            if parked_count:
                note_parts += f" ({parked_count} parked)"

            alert_base = {
                "lat": mid_lat,
                "lon": mid_lon,
                "aircraft_count": len(cluster),
                "parked_count": parked_count,
                "countries": distinct_countries,
                "icao24_list": [c["icao24"] for c in cluster],
                "note": note_parts,
            }
            if hub:
                alert_base["city"] = hub["name"]
                alert_base["hub"] = hub["name"]
            elif approaching_hub:
                alert_base["hub"] = approaching_hub
            if approaching_hub:
                alert_base["approaching_hub"] = approaching_hub

            if crisis_hit:
                if official_statement:
                    alert_base.update(
                        {
                            "id": f"summit-{int(mid_lat * 100)}-{int(mid_lon * 100)}",
                            "type": "summit_match",
                            "severity": "LOW",
                            "title": (
                                f"Publicly Acknowledged Convergence — "
                                f"{hub['name'] if hub else approaching_hub}"
                            ),
                            "context_reason": (
                                f"Recent official statement by {official_statement.get('source', 'an official source')}: "
                                f"\"{official_statement.get('title', '')}\""
                            ),
                            "context_headline": official_statement.get("title"),
                            "source_url": official_statement.get("source_url"),
                            "official_statement": official_statement,
                            "score": 20,
                            "matched_crisis_countries": crisis_hit.get("matched_crisis_countries", []),
                        }
                    )
                else:
                    silence_bonus = 25 if hub and multi_country_crisis else 0
                    alert_base.update(
                        {
                            "id": f"backchannel-{int(mid_lat * 100)}-{int(mid_lon * 100)}",
                            "type": "backchannel_alert",
                            "severity": "CRITICAL",
                            "title": (
                                f"Possible Backchannel — {hub['name']}"
                                if hub
                                else f"Possible Backchannel ({', '.join(distinct_countries)})"
                            ),
                            "context_reason": crisis_hit["context_reason"],
                            "context_headline": crisis_hit.get("context_headline"),
                            "source_url": crisis_hit.get("source_url"),
                            "official_silence_bonus": silence_bonus,
                            "score": 45 + min(20, parked_count * 10) + silence_bonus,
                            "matched_crisis_countries": crisis_hit.get("matched_crisis_countries", []),
                            "context_score": crisis_hit.get("context_score"),
                            "corroboration_count": crisis_hit.get("corroboration_count", 0),
                        }
                    )
                if crisis_hit.get("matched_crisis_pair"):
                    alert_base["matched_crisis_pair"] = crisis_hit["matched_crisis_pair"]
                alert_base.setdefault("context_score", crisis_hit.get("context_score"))
                alert_base.setdefault(
                    "corroboration_count",
                    crisis_hit.get("corroboration_count", 0),
                )
            elif official_statement:
                hub_name = hub["name"] if hub else approaching_hub
                alert_base.update(
                    {
                        "id": f"summit-{int(mid_lat * 100)}-{int(mid_lon * 100)}",
                        "type": "summit_match",
                        "severity": "LOW",
                        "title": f"Publicly Acknowledged Convergence — {hub_name}",
                        "context_reason": (
                            f"Recent official statement by {official_statement.get('source', 'an official source')}: "
                            f"\"{official_statement.get('title', '')}\""
                        ),
                        "context_headline": official_statement.get("title"),
                        "source_url": official_statement.get("source_url"),
                        "official_statement": official_statement,
                        "score": 20,
                        "matched_crisis_countries": [],
                    }
                )
            elif hub or approaching_hub:
                hub_name = hub["name"] if hub else approaching_hub
                alert_base.update(
                    {
                        "id": f"backchannel-{int(mid_lat * 100)}-{int(mid_lon * 100)}",
                        "type": "backchannel_alert",
                        "severity": "HIGH",
                        "title": f"Unscheduled Convergence — {hub_name} (Neutral Hub)",
                        "context_reason": (
                            f"{len(cluster)} official aircraft from {', '.join(distinct_countries)} "
                            f"converging at neutral mediation hub {hub_name} with no public summit in agenda.json"
                            + (f" ({parked_count} recently parked)." if parked_count else ".")
                        ),
                        "context_headline": None,
                        "source_url": None,
                        "score": 25,
                        "matched_crisis_countries": [],
                    }
                )
            else:
                severity = "HIGH" if len(distinct_countries) >= 3 else "MEDIUM"
                alert_base.update(
                    {
                        "id": f"anomaly-{int(mid_lat * 100)}-{int(mid_lon * 100)}",
                        "type": "anomaly",
                        "severity": severity,
                    }
                )

            if official_context:
                apply_official_status(alert_base, distinct_countries, crisis_context, now=now)
            apply_novel_hub(alert_base, cluster)
            alerts.append(alert_base)

    for flight in unmatched:
        icao = flight.get("icao24", "").lower()
        hub_name = flight.get("approaching_hub")
        if (
            not hub_name
            or icao in clustered_icao24s
            or flight.get("status") == "PARKED"
        ):
            continue
        alert = {
            "id": f"hub-approach-{icao}-{re.sub(r'[^a-z0-9]+', '-', hub_name.lower()).strip('-')}",
            "type": "hub_approach",
            "severity": "MEDIUM",
            "title": f"Aircraft Approaching {hub_name}",
            "city": hub_name,
            "hub": hub_name,
            "lat": flight["lat"],
            "lon": flight["lon"],
            "aircraft_count": 1,
            "parked_count": 0,
            "countries": [flight["country_code"]],
            "icao24_list": [icao],
            "approaching_hub": hub_name,
            "approaching_hub_dist_km": flight.get("approaching_hub_dist_km"),
            "approaching_hub_eta_min": flight.get("approaching_hub_eta_min"),
            "note": "Aircraft descending and heading toward a neutral hub.",
        }
        apply_official_status(alert, alert["countries"], crisis_context, now=now)
        apply_novel_hub(alert, [flight])
        alerts.append(alert)
    return alerts


def append_trail_point(prev_trail, lat, lon, altitude_ft, ts_iso):
    """Mantiene las últimas TRAIL_MAX_POINTS posiciones relevantes de una aeronave."""
    trail = list(prev_trail or [])
    new_pt = {
        "lat": round(float(lat), 5),
        "lon": round(float(lon), 5),
        "altitude_ft": int(altitude_ft),
        "ts": ts_iso,
    }
    if trail:
        last = trail[-1]
        dist = haversine(last["lat"], last["lon"], new_pt["lat"], new_pt["lon"])
        if dist < TRAIL_MIN_MOVE_KM:
            return trail[-TRAIL_MAX_POINTS:]
    trail.append(new_pt)
    return trail[-TRAIL_MAX_POINTS:]


def update_last_seen_and_parked(prev_last_seen, active_flights, active_events, now):
    """Actualiza el registro de últimas posiciones + trazas y devuelve (updated_last_seen, parked_flights)."""
    prev_map = {k.lower(): v for k, v in (prev_last_seen or {}).items()}
    updated_last_seen = {}
    seen_now_icaos = set()

    for f in active_flights:
        icao = f["icao24"].lower()
        seen_now_icaos.add(icao)
        prev_rec = prev_map.get(icao, {})
        trail = append_trail_point(
            prev_rec.get("trail"), f["lat"], f["lon"], f["altitude_ft"], f["last_seen_at"]
        )
        f["trail"] = trail
        updated_last_seen[icao] = {
            "icao24": icao,
            "registration": f["registration"],
            "country": f["country"],
            "country_code": f["country_code"],
            "aircraft_type": f["aircraft_type"],
            "operator": f["operator"],
            "lat": f["lat"],
            "lon": f["lon"],
            "altitude_ft": f["altitude_ft"],
            "track": f.get("track"),
            "last_seen_at": f["last_seen_at"],
            "status": f["status"],
            "trail": trail,
            "callsign": f.get("callsign", ""),
            "alt_baro": f.get("alt_baro"),
            "baro_rate": f.get("baro_rate"),
            "geom_rate": f.get("geom_rate"),
            "gs": f.get("gs"),
            "squawk": f.get("squawk"),
            "emergency_squawk": f.get("emergency_squawk", False),
            "approaching_hub": f.get("approaching_hub"),
            "approaching_hub_dist_km": f.get("approaching_hub_dist_km"),
            "approaching_hub_eta_min": f.get("approaching_hub_eta_min"),
            "novel_hub": f.get("novel_hub", False),
            "baseline_hub": f.get("baseline_hub"),
            "severity": f.get("severity"),
            **telemetry_snapshot(f),
            **flight_session_snapshot(f),
        }

    parked_flights = []
    for icao_l, rec in prev_map.items():
        if icao_l in seen_now_icaos:
            continue

        last_dt = parse_iso_utc(rec.get("last_seen_at"))
        lat = rec.get("lat")
        lon = rec.get("lon")
        if last_dt is None or lat is None or lon is None:
            continue

        age_hours = max(0.0, (now - last_dt).total_seconds() / 3600.0)
        if age_hours > PARKED_MAX_AGE_HOURS:
            continue

        prev_status = rec.get("status", "")
        prev_alt = rec.get("altitude_ft", 0)
        eligible = (
            prev_status in ("ON_GROUND", "PARKED")
            or (isinstance(prev_alt, (int, float)) and prev_alt <= PARKED_APPROACH_ALT_FT)
        )
        if not eligible:
            continue

        trail = list(rec.get("trail") or [])[-TRAIL_MAX_POINTS:]
        parked_record = {
            "icao24": icao_l,
            "registration": rec["registration"],
            "country": rec["country"],
            "country_code": rec["country_code"],
            "aircraft_type": rec["aircraft_type"],
            "operator": rec["operator"],
            "lat": lat,
            "lon": lon,
            "altitude_ft": int(prev_alt) if isinstance(prev_alt, (int, float)) else 0,
            "track": rec.get("track"),
            "last_seen_at": rec["last_seen_at"],
            "status": "PARKED",
            "trail": trail,
            "callsign": rec.get("callsign", ""),
            "alt_baro": rec.get("alt_baro"),
            "baro_rate": rec.get("baro_rate"),
            "geom_rate": rec.get("geom_rate"),
            "gs": rec.get("gs"),
            "squawk": rec.get("squawk"),
            "emergency_squawk": rec.get("emergency_squawk", is_emergency_squawk(rec.get("squawk"))),
            "approaching_hub": rec.get("approaching_hub"),
            "approaching_hub_dist_km": rec.get("approaching_hub_dist_km"),
            "approaching_hub_eta_min": rec.get("approaching_hub_eta_min"),
            "novel_hub": rec.get("novel_hub", False),
            "baseline_hub": rec.get("baseline_hub"),
            "severity": rec.get("severity"),
            "went_dark_near_hub": rec.get("went_dark_near_hub", False),
            "dark_reason": rec.get("dark_reason"),
            **telemetry_snapshot(rec),
            **flight_session_snapshot(rec),
        }
        updated_last_seen[icao_l] = parked_record

        matched_event_ids = find_matched_event_ids(lat, lon, active_events)
        parked_flights.append(
            {
                **parked_record,
                "callsign": rec.get("callsign", ""),
                "on_ground": True,
                "speed_kt": round(rec.get("gs", 0) or 0),
                "track": rec.get("track"),
                "age_hours": round(age_hours, 2),
                "matched_events": matched_event_ids,
            }
        )

    parked_flights.sort(key=lambda x: x["age_hours"])
    return updated_last_seen, parked_flights


def detect_went_dark_flights(previous_state, active_flights, parked_flights, last_seen, now):
    current_icao24s = {flight["icao24"].lower() for flight in active_flights}
    parked_by_icao24 = {flight["icao24"].lower(): flight for flight in parked_flights}
    previous_flights = (previous_state or {}).get("active_flights", [])

    for previous in previous_flights:
        icao = (previous.get("icao24") or "").lower()
        if not icao or icao in current_icao24s:
            continue

        lat = previous.get("lat")
        lon = previous.get("lon")
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            continue

        nearest_hub = min(
            NEUTRAL_HUBS,
            key=lambda hub: haversine(lat, lon, hub["lat"], hub["lon"]),
        )
        hub_distance = haversine(lat, lon, nearest_hub["lat"], nearest_hub["lon"])
        alt_baro = previous.get("alt_baro")
        altitude = alt_baro if isinstance(alt_baro, (int, float)) else previous.get("altitude_ft")
        baro_rate = previous.get("baro_rate")
        low_and_descending = (
            isinstance(altitude, (int, float))
            and altitude < 12000
            and isinstance(baro_rate, (int, float))
            and baro_rate < -300
        )
        if hub_distance >= 250 and not low_and_descending:
            continue

        last_seen_at = previous.get("last_seen_at") or (previous_state or {}).get("generated_at")
        dark_record = {
            **previous,
            **telemetry_snapshot(previous),
            **flight_session_snapshot(previous),
            "icao24": icao,
            "status": "PARKED",
            "last_seen_at": last_seen_at,
            "went_dark_near_hub": True,
            "dark_reason": "possible_landing",
            "trail": list(previous.get("trail") or [])[-TRAIL_MAX_POINTS:],
            "squawk": previous.get("squawk"),
            "emergency_squawk": previous.get(
                "emergency_squawk", is_emergency_squawk(previous.get("squawk"))
            ),
            "novel_hub": previous.get("novel_hub", False),
            "baseline_hub": previous.get("baseline_hub") or (
                nearest_hub["name"] if hub_distance < 250 else None
            ),
        }
        age_hours = 0.0
        last_seen_dt = parse_iso_utc(last_seen_at)
        if last_seen_dt:
            age_hours = max(0.0, (now - last_seen_dt).total_seconds() / 3600.0)
        dark_record["age_hours"] = round(age_hours, 2)

        existing = parked_by_icao24.get(icao)
        if existing:
            existing.update(dark_record)
        else:
            dark_record.setdefault("callsign", "")
            dark_record.setdefault("on_ground", False)
            dark_record.setdefault("speed_kt", dark_record.get("gs", 0) or 0)
            dark_record.setdefault("track", None)
            dark_record.setdefault("matched_events", [])
            parked_flights.append(dark_record)
            parked_by_icao24[icao] = dark_record

        last_seen[icao] = {
            key: value
            for key, value in dark_record.items()
            if key not in {"age_hours", "matched_events", "on_ground", "speed_kt"}
        }

    parked_flights.sort(key=lambda flight: flight.get("age_hours", 0))
    return parked_flights, last_seen


def update_alert_history(prev_history, current_alerts, now, now_iso):
    """Mantiene historial deduplicado de los últimos 30 días de alertas."""
    kept = []
    for entry in prev_history or []:
        last_dt = parse_iso_utc(entry.get("last_seen_at") or entry.get("first_seen_at"))
        if last_dt is None:
            continue
        age_days = (now - last_dt).total_seconds() / 86400.0
        if age_days <= HISTORY_MAX_DAYS:
            kept.append(dict(entry))

    for alert in current_alerts:
        matched_entry = None
        for entry in kept:
            if entry.get("id") != alert.get("id") or entry.get("type") != alert.get("type"):
                continue
            last_dt = parse_iso_utc(entry.get("last_seen_at") or entry.get("first_seen_at"))
            if last_dt and (now - last_dt).total_seconds() / 3600.0 <= HISTORY_DEDUPE_HOURS:
                matched_entry = entry
                break

        if matched_entry:
            matched_entry["last_seen_at"] = now_iso
            matched_entry["aircraft_count"] = max(
                matched_entry.get("aircraft_count", 0), alert.get("aircraft_count", 0)
            )
            matched_entry["parked_count"] = max(
                matched_entry.get("parked_count", 0), alert.get("parked_count", 0)
            )
            matched_entry["countries"] = sorted(
                set(matched_entry.get("countries", [])) | set(alert.get("countries", []))
            )
            matched_entry["icao24_list"] = sorted(
                set(matched_entry.get("icao24_list", [])) | set(alert.get("icao24_list", []))
            )
            severity_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
            current_severity = severity_order.get(alert.get("severity"), 4)
            saved_severity = severity_order.get(matched_entry.get("severity"), 4)
            if current_severity < saved_severity:
                matched_entry["severity"] = alert.get("severity")
            if alert.get("context_reason") and not matched_entry.get("context_reason"):
                matched_entry["context_reason"] = alert.get("context_reason")
                matched_entry["source_url"] = alert.get("source_url")
            for key in (
                "official_status",
                "official_statement_status",
                "official_statement",
                "official_statement_url",
                "context_score",
                "corroboration_count",
                "novel_hub",
                "novel_hub_name",
                "baseline_hub",
                "host_hub",
                "host_codes",
                "host_airports",
                "virtual_pair",
                "virtual_pairs",
                "is_hot_pair",
                "official_silence_48h",
                "distance_km",
                "went_dark_near_hub",
                "dark_reason",
            ):
                if key in alert:
                    matched_entry[key] = alert[key]
        else:
            kept.append(
                {
                    "id": alert.get("id"),
                    "type": alert.get("type"),
                    "severity": alert.get("severity"),
                    "title": alert.get("title"),
                    "city": alert.get("city"),
                    "hub": alert.get("hub"),
                    "lat": alert.get("lat"),
                    "lon": alert.get("lon"),
                    "aircraft_count": alert.get("aircraft_count", 0),
                    "parked_count": alert.get("parked_count", 0),
                    "countries": list(alert.get("countries", [])),
                    "icao24_list": list(alert.get("icao24_list", [])),
                    "context_reason": alert.get("context_reason"),
                    "source_url": alert.get("source_url"),
                    "official_status": alert.get("official_status"),
                    "official_statement_status": alert.get("official_statement_status"),
                    "official_statement": alert.get("official_statement"),
                    "official_statement_url": alert.get("official_statement_url"),
                    "context_score": alert.get("context_score"),
                    "corroboration_count": alert.get("corroboration_count", 0),
                    "novel_hub": alert.get("novel_hub", False),
                    "novel_hub_name": alert.get("novel_hub_name"),
                    "baseline_hub": alert.get("baseline_hub"),
                    "host_hub": alert.get("host_hub"),
                    "host_codes": alert.get("host_codes"),
                    "host_airports": alert.get("host_airports"),
                    "virtual_pair": alert.get("virtual_pair"),
                    "virtual_pairs": alert.get("virtual_pairs"),
                    "is_hot_pair": alert.get("is_hot_pair"),
                    "official_silence_48h": alert.get("official_silence_48h"),
                    "distance_km": alert.get("distance_km"),
                    "note": alert.get("note"),
                    "first_seen_at": now_iso,
                    "last_seen_at": now_iso,
                }
            )

    kept.sort(key=lambda e: e.get("last_seen_at") or e.get("first_seen_at") or "", reverse=True)
    return kept[:HISTORY_MAX_ENTRIES]


def main():
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat().replace("+00:00", "Z")

    fleet = load_json(FLEET_PATH, default=[])
    agenda = load_json(AGENDA_PATH, default=[])
    crisis_context = load_json(CRISIS_CONTEXT_PATH, default={}) or {}
    prev_last_seen = load_json(LAST_SEEN_PATH, default={}) or {}
    prev_history = load_json(HISTORY_PATH, default=[]) or []
    prev_state = load_json(STATE_PATH, default={}) or {}
    baseline = load_json(BASELINE_PATH, default={}) or {}
    flight_sessions = load_json(FLIGHT_SESSIONS_PATH, default={}) or {}

    fleet_map = {item["icao24"].lower(): item for item in fleet}
    icao_list = list(fleet_map.keys())
    active_events = get_active_events(agenda, now=now)

    print(f"Consultando {len(icao_list)} aeronaves en ADSB.lol...")
    raw_ac = fetch_aircraft_positions(icao_list)
    print(f"Aeronaves activas detectadas ahora mismo: {len(raw_ac)}")

    active_flights = []
    for ac in raw_ac:
        hex_code = ac.get("hex", "").lower()
        lat = ac.get("lat")
        lon = ac.get("lon")
        if hex_code not in fleet_map or lat is None or lon is None:
            continue

        meta = fleet_map[hex_code]
        matched_event_ids = find_matched_event_ids(lat, lon, active_events)

        raw_alt = ac.get("alt_baro")
        on_ground = raw_alt == "ground"
        altitude_ft = 0 if on_ground or not isinstance(raw_alt, (int, float)) else int(raw_alt)
        status = "ON_GROUND" if on_ground else "IN_FLIGHT"
        approach = detect_approaching_hub(ac)
        squawk = ac.get("squawk")

        active_flights.append(
            {
                "icao24": hex_code,
                "registration": meta["registration"],
                "callsign": (ac.get("flight") or "").strip(),
                "country": meta["country"],
                "country_code": meta["country_code"],
                "aircraft_type": meta["aircraft_type"],
                "operator": meta["operator"],
                "lat": lat,
                "lon": lon,
                "altitude_ft": altitude_ft,
                "on_ground": on_ground,
                "speed_kt": round(ac.get("gs", 0) or 0),
                **telemetry_snapshot(ac),
                "emergency_squawk": is_emergency_squawk(squawk),
                "approaching_hub": approach["approaching_hub"] if approach else None,
                "approaching_hub_dist_km": (
                    approach["approaching_hub_dist_km"] if approach else None
                ),
                "approaching_hub_eta_min": (
                    approach["approaching_hub_eta_min"] if approach else None
                ),
                "status": status,
                "last_seen_at": now_iso,
                "matched_events": matched_event_ids,
            }
        )

    flight_sessions = update_flight_sessions(
        flight_sessions,
        active_flights,
        now,
        now_iso,
    )
    baseline = update_hub_baseline(baseline, active_flights, now, now_iso)

    # Memoria de últimas posiciones + trazas (<= 36h en tierra / aproximación / despegue -> PARKED)
    updated_last_seen, parked_flights = update_last_seen_and_parked(
        prev_last_seen, active_flights, active_events, now
    )
    if raw_ac:
        parked_flights, updated_last_seen = detect_went_dark_flights(
            prev_state,
            active_flights,
            parked_flights,
            updated_last_seen,
            now,
        )

    with open(LAST_SEEN_PATH, "w", encoding="utf-8") as f:
        json.dump(updated_last_seen, f, indent=2, ensure_ascii=False)
        f.write("\n")
    with open(BASELINE_PATH, "w", encoding="utf-8") as f:
        json.dump(baseline, f, indent=2, ensure_ascii=False)
        f.write("\n")
    with open(FLIGHT_SESSIONS_PATH, "w", encoding="utf-8") as f:
        json.dump(flight_sessions, f, indent=2, ensure_ascii=False)
        f.write("\n")

    # Cruzar eventos y backchannels considerando vuelos en vivo + PARKED recientes
    tracked_flights = active_flights + parked_flights
    matches = []
    for ev in active_events:
        ev_flights = [f for f in tracked_flights if ev["id"] in f.get("matched_events", [])]
        if ev_flights:
            countries = sorted(list({f["country_code"] for f in ev_flights}))
            parked_count = sum(1 for f in ev_flights if f.get("status") == "PARKED")
            match = {
                "id": f"match-{ev['id']}",
                "type": "summit_match",
                "severity": "HIGH" if len(countries) >= 2 else "LOW",
                "city": ev["city"],
                "lat": ev["lat"],
                "lon": ev["lon"],
                "aircraft_count": len(ev_flights),
                "parked_count": parked_count,
                "countries": countries,
                "icao24_list": [f["icao24"] for f in ev_flights],
                "event_id": ev["id"],
                "title": ev["title"],
                "source_url": ev["source_url"],
            }
            event_hub = find_neutral_hub(ev["lat"], ev["lon"])
            has_approaching_flight = any(f.get("approaching_hub") for f in ev_flights)
            if event_hub or has_approaching_flight:
                if event_hub:
                    match["hub"] = event_hub["name"]
                apply_official_status(match, countries, crisis_context, now=now)
                apply_novel_hub(match, ev_flights)
            matches.append(match)

    anomalies = detect_anomalies(tracked_flights, crisis_context=crisis_context, now=now)
    host_visit_alerts = detect_unannounced_host_visits(
        active_flights,
        crisis_context=crisis_context,
        baseline=baseline,
        now=now,
    )

    severity_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    all_alerts = sorted(
        matches + anomalies + host_visit_alerts,
        key=lambda a: (severity_rank.get(a.get("severity", "LOW"), 4), a.get("type", "")),
    )

    # Historial persistente de alertas (30 días)
    updated_history = update_alert_history(prev_history, all_alerts, now, now_iso)
    with open(HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(updated_history, f, indent=2, ensure_ascii=False)
        f.write("\n")

    crisis_summary = {
        "updated_at": crisis_context.get("updated_at"),
        "sources": crisis_context.get("sources", []),
        "hotspot_count": len(crisis_context.get("hotspots", [])),
        "pair_count": len(crisis_context.get("active_country_pairs", [])),
        "top_hotspots": [
            {"country_code": h["country_code"], "score": h["score"]}
            for h in crisis_context.get("hotspots", [])[:6]
        ],
        "top_country_pairs": [
            {
                "pair": pair.get("pair", []),
                "score": pair.get("score"),
                "title": pair.get("title"),
                "corroboration_count": pair.get("corroboration_count", 0),
            }
            for pair in crisis_context.get("active_country_pairs", [])[:6]
        ],
    }

    state = {
        "generated_at": now_iso,
        "attribution": "Flight positions via ADSB.lol (ODbL 1.0)",
        "disclaimer": "Official aircraft presence does not confirm the identity of passengers on board.",
        "crisis_summary": crisis_summary,
        "active_flights": active_flights,
        "parked_flights": parked_flights,
        "matches_and_anomalies": all_alerts,
        "alert_history": updated_history[:HISTORY_STATE_LIMIT],
        "active_events": active_events,
    }

    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
        f.write("\n")

    backchannels = sum(1 for a in anomalies if a["type"] == "backchannel_alert")
    regular_anomalies = len(anomalies) - backchannels
    print(
        f"OK -> Guardado {STATE_PATH} "
        f"({len(active_flights)} activos, {len(parked_flights)} parked, "
        f"{len(matches)} matches, {backchannels} backchannels, {regular_anomalies} anomalías, "
        f"{len(host_visit_alerts)} visitas a sedes, "
        f"{len(updated_history)} en historial)"
    )


if __name__ == "__main__":
    main()
