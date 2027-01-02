import json
import math
import os
from datetime import datetime, timezone
import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLEET_PATH = os.path.join(BASE_DIR, "data", "fleet.json")
AGENDA_PATH = os.path.join(BASE_DIR, "data", "agenda.json")
CRISIS_CONTEXT_PATH = os.path.join(BASE_DIR, "data", "crisis_context.json")
STATE_PATH = os.path.join(BASE_DIR, "data", "state.json")

# Radios de detección (km)
EVENT_RADIUS_KM = 150.0        # Proximidad a un evento de agenda.json
ANOMALY_RADIUS_KM = 100.0      # Convergencia de 2+ países sin evento público
NEUTRAL_HUB_RADIUS_KM = 65.0   # Proximidad a un hub neutral clásico de mediación

# Hubs neutrales históricos de diplomacia discreta / backchannels
NEUTRAL_HUBS = [
    {"name": "Geneva", "country_code": "CH", "lat": 46.2044, "lon": 6.1432},
    {"name": "Zurich", "country_code": "CH", "lat": 47.3769, "lon": 8.5417},
    {"name": "Bern", "country_code": "CH", "lat": 46.9480, "lon": 7.4474},
    {"name": "Vienna", "country_code": "AT", "lat": 48.2082, "lon": 16.3738},
    {"name": "Muscat", "country_code": "OM", "lat": 23.5880, "lon": 58.3829},
    {"name": "Doha", "country_code": "QA", "lat": 25.2854, "lon": 51.5310},
    {"name": "Ankara", "country_code": "TR", "lat": 39.9334, "lon": 32.8597},
    {"name": "Helsinki", "country_code": "FI", "lat": 60.1699, "lon": 24.9384},
    {"name": "Singapore", "country_code": "SG", "lat": 1.3521, "lon": 103.8198},
]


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


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[WARN] No se pudo leer {path}: {e}")
        return default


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


def get_active_events(agenda):
    """Filtra los eventos cuya ventana de fechas incluye el momento actual."""
    now = datetime.now(timezone.utc)
    active = []
    for ev in agenda:
        start = datetime.fromisoformat(ev["date_start"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(ev["date_end"].replace("Z", "+00:00"))
        if start <= now <= end:
            active.append(ev)
    return active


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
            "matched_crisis_countries": matched_ccs,
        }

    return None


def detect_anomalies(flights, crisis_context=None):
    """Detecta 2+ aeronaves de distintos países a menos de ANOMALY_RADIUS_KM sin evento asociado."""
    unmatched = [f for f in flights if not f["matched_events"]]
    alerts = []
    visited = set()

    for i, f1 in enumerate(unmatched):
        if i in visited:
            continue
        cluster = [f1]
        for j, f2 in enumerate(unmatched):
            if i != j and j not in visited:
                dist = haversine(f1["lat"], f1["lon"], f2["lat"], f2["lon"])
                if dist <= ANOMALY_RADIUS_KM:
                    cluster.append(f2)
                    visited.add(j)

        distinct_countries = sorted(list({c["country_code"] for c in cluster}))
        if len(distinct_countries) >= 2:
            visited.add(i)
            mid_lat = round(sum(c["lat"] for c in cluster) / len(cluster), 4)
            mid_lon = round(sum(c["lon"] for c in cluster) / len(cluster), 4)
            hub = find_neutral_hub(mid_lat, mid_lon)
            crisis_hit = match_crisis_context(distinct_countries, crisis_context, hub=hub)

            alert_base = {
                "lat": mid_lat,
                "lon": mid_lon,
                "aircraft_count": len(cluster),
                "countries": distinct_countries,
                "icao24_list": [c["icao24"] for c in cluster],
                "note": (
                    f"{len(cluster)} official aircraft from {len(distinct_countries)} countries "
                    f"within {int(ANOMALY_RADIUS_KM)} km with no public summit in agenda.json"
                ),
            }
            if hub:
                alert_base["city"] = hub["name"]
                alert_base["hub"] = hub["name"]

            if crisis_hit:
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
                        "matched_crisis_countries": crisis_hit.get("matched_crisis_countries", []),
                    }
                )
                if crisis_hit.get("matched_crisis_pair"):
                    alert_base["matched_crisis_pair"] = crisis_hit["matched_crisis_pair"]
            elif hub:
                alert_base.update(
                    {
                        "id": f"backchannel-{int(mid_lat * 100)}-{int(mid_lon * 100)}",
                        "type": "backchannel_alert",
                        "severity": "HIGH",
                        "title": f"Unscheduled Convergence — {hub['name']} (Neutral Hub)",
                        "context_reason": (
                            f"{len(cluster)} official aircraft from {', '.join(distinct_countries)} "
                            f"converging at neutral mediation hub {hub['name']} with no public summit in agenda.json."
                        ),
                        "context_headline": None,
                        "source_url": None,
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

            alerts.append(alert_base)
    return alerts


def main():
    fleet = load_json(FLEET_PATH, default=[])
    agenda = load_json(AGENDA_PATH, default=[])
    crisis_context = load_json(CRISIS_CONTEXT_PATH, default={}) or {}

    fleet_map = {item["icao24"].lower(): item for item in fleet}
    icao_list = list(fleet_map.keys())
    active_events = get_active_events(agenda)

    print(f"Consultando {len(icao_list)} aeronaves en ADSB.lol...")
    raw_ac = fetch_aircraft_positions(icao_list)
    print(f"Aeronaves activas detectadas ahora mismo: {len(raw_ac)}")

    active_flights = []
    matches = []

    for ac in raw_ac:
        hex_code = ac.get("hex", "").lower()
        lat = ac.get("lat")
        lon = ac.get("lon")
        if hex_code not in fleet_map or lat is None or lon is None:
            continue

        meta = fleet_map[hex_code]
        matched_event_ids = []

        for ev in active_events:
            dist = haversine(lat, lon, ev["lat"], ev["lon"])
            if dist <= EVENT_RADIUS_KM:
                matched_event_ids.append(ev["id"])

        raw_alt = ac.get("alt_baro", 0)
        on_ground = raw_alt == "ground"
        altitude_ft = 0 if on_ground or not isinstance(raw_alt, (int, float)) else int(raw_alt)

        flight_obj = {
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
            "track": ac.get("track"),
            "matched_events": matched_event_ids,
        }
        active_flights.append(flight_obj)

    # Agrupar coincidencias por evento
    for ev in active_events:
        ev_flights = [f for f in active_flights if ev["id"] in f["matched_events"]]
        if ev_flights:
            countries = sorted(list({f["country_code"] for f in ev_flights}))
            matches.append(
                {
                    "id": f"match-{ev['id']}",
                    "type": "summit_match",
                    "severity": "HIGH" if len(countries) >= 2 else "LOW",
                    "city": ev["city"],
                    "lat": ev["lat"],
                    "lon": ev["lon"],
                    "aircraft_count": len(ev_flights),
                    "countries": countries,
                    "icao24_list": [f["icao24"] for f in ev_flights],
                    "event_id": ev["id"],
                    "title": ev["title"],
                    "source_url": ev["source_url"],
                }
            )

    anomalies = detect_anomalies(active_flights, crisis_context=crisis_context)

    severity_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    all_alerts = sorted(
        matches + anomalies,
        key=lambda a: (severity_rank.get(a.get("severity", "LOW"), 4), a.get("type", "")),
    )

    crisis_summary = {
        "updated_at": crisis_context.get("updated_at"),
        "sources": crisis_context.get("sources", []),
        "hotspot_count": len(crisis_context.get("hotspots", [])),
        "pair_count": len(crisis_context.get("active_country_pairs", [])),
        "top_hotspots": [
            {"country_code": h["country_code"], "score": h["score"]}
            for h in crisis_context.get("hotspots", [])[:6]
        ],
    }

    state = {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "attribution": "Flight positions via ADSB.lol (ODbL 1.0)",
        "disclaimer": "Official aircraft presence does not confirm the identity of passengers on board.",
        "crisis_summary": crisis_summary,
        "active_flights": active_flights,
        "matches_and_anomalies": all_alerts,
        "active_events": active_events,
    }

    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
        f.write("\n")

    backchannels = sum(1 for a in anomalies if a["type"] == "backchannel_alert")
    regular_anomalies = len(anomalies) - backchannels
    print(
        f"OK -> Guardado {STATE_PATH} "
        f"({len(active_flights)} vuelos, {len(matches)} matches, "
        f"{backchannels} backchannels, {regular_anomalies} anomalías)"
    )


if __name__ == "__main__":
    main()
