import json
import math
import os
from datetime import datetime, timezone
import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLEET_PATH = os.path.join(BASE_DIR, "data", "fleet.json")
AGENDA_PATH = os.path.join(BASE_DIR, "data", "agenda.json")
STATE_PATH = os.path.join(BASE_DIR, "data", "state.json")

# Radios de detección (km)
EVENT_RADIUS_KM = 150.0      # Proximidad a un evento de agenda.json
ANOMALY_RADIUS_KM = 100.0    # Convergencia de 2+ países sin evento público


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


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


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


def detect_anomalies(flights):
    """Detecta 2+ aeronaves de distintos países a menos de ANOMALY_RADIUS_KM sin evento asociado."""
    unmatched = [f for f in flights if not f["matched_events"]]
    anomalies = []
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
            severity = "HIGH" if len(distinct_countries) >= 3 else "MEDIUM"
            anomalies.append(
                {
                    "id": f"anomaly-{int(mid_lat * 100)}-{int(mid_lon * 100)}",
                    "type": "anomaly",
                    "severity": severity,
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
            )
    return anomalies


def main():
    fleet = load_json(FLEET_PATH)
    agenda = load_json(AGENDA_PATH)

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

    anomalies = detect_anomalies(active_flights)

    state = {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "attribution": "Flight positions via ADSB.lol (ODbL 1.0)",
        "disclaimer": "Official aircraft presence does not confirm the identity of passengers on board.",
        "active_flights": active_flights,
        "matches_and_anomalies": matches + anomalies,
        "active_events": active_events,
    }

    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)

    print(
        f"OK -> Guardado {STATE_PATH} "
        f"({len(active_flights)} vuelos, {len(matches)} matches, {len(anomalies)} anomalías)"
    )


if __name__ == "__main__":
    main()