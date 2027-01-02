import json
import math
import os
from datetime import datetime, timezone
import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLEET_PATH = os.path.join(BASE_DIR, "data", "fleet.json")
AGENDA_PATH = os.path.join(BASE_DIR, "data", "agenda.json")
CRISIS_CONTEXT_PATH = os.path.join(BASE_DIR, "data", "crisis_context.json")
LAST_SEEN_PATH = os.path.join(BASE_DIR, "data", "last_seen.json")
HISTORY_PATH = os.path.join(BASE_DIR, "data", "history.json")
STATE_PATH = os.path.join(BASE_DIR, "data", "state.json")

# Radios de detección (km)
EVENT_RADIUS_KM = 150.0        # Proximidad a un evento de agenda.json
ANOMALY_RADIUS_KM = 100.0      # Convergencia de 2+ países sin evento público
NEUTRAL_HUB_RADIUS_KM = 65.0   # Proximidad a un hub neutral clásico de mediación

# Persistencia de aeronaves estacionadas y trazas
PARKED_MAX_AGE_HOURS = 36.0
PARKED_APPROACH_ALT_FT = 10000
TRAIL_MAX_POINTS = 8
TRAIL_MIN_MOVE_KM = 0.5

# Historial de alertas
HISTORY_MAX_DAYS = 30.0
HISTORY_MAX_ENTRIES = 200
HISTORY_DEDUPE_HOURS = 6.0
HISTORY_STATE_LIMIT = 30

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
    """Detecta 2+ aeronaves (en vivo o PARKED) de distintos países a menos de ANOMALY_RADIUS_KM sin evento."""
    unmatched = [f for f in flights if not f.get("matched_events")]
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
                            f"converging at neutral mediation hub {hub['name']} with no public summit in agenda.json"
                            + (f" ({parked_count} recently parked)." if parked_count else ".")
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
            "last_seen_at": f["last_seen_at"],
            "status": f["status"],
            "trail": trail,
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
            "last_seen_at": rec["last_seen_at"],
            "status": "PARKED",
            "trail": trail,
        }
        updated_last_seen[icao_l] = parked_record

        matched_event_ids = find_matched_event_ids(lat, lon, active_events)
        parked_flights.append(
            {
                **parked_record,
                "callsign": "",
                "on_ground": True,
                "speed_kt": 0,
                "track": None,
                "age_hours": round(age_hours, 2),
                "matched_events": matched_event_ids,
            }
        )

    parked_flights.sort(key=lambda x: x["age_hours"])
    return updated_last_seen, parked_flights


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
            if alert.get("severity") == "CRITICAL":
                matched_entry["severity"] = "CRITICAL"
            if alert.get("context_reason") and not matched_entry.get("context_reason"):
                matched_entry["context_reason"] = alert.get("context_reason")
                matched_entry["source_url"] = alert.get("source_url")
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

        raw_alt = ac.get("alt_baro", 0)
        on_ground = raw_alt == "ground"
        altitude_ft = 0 if on_ground or not isinstance(raw_alt, (int, float)) else int(raw_alt)
        status = "ON_GROUND" if on_ground else "IN_FLIGHT"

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
                "track": ac.get("track"),
                "status": status,
                "last_seen_at": now_iso,
                "matched_events": matched_event_ids,
            }
        )

    # Memoria de últimas posiciones + trazas (<= 36h en tierra / aproximación / despegue -> PARKED)
    updated_last_seen, parked_flights = update_last_seen_and_parked(
        prev_last_seen, active_flights, active_events, now
    )

    with open(LAST_SEEN_PATH, "w", encoding="utf-8") as f:
        json.dump(updated_last_seen, f, indent=2, ensure_ascii=False)
        f.write("\n")

    # Cruzar eventos y backchannels considerando vuelos en vivo + PARKED recientes
    tracked_flights = active_flights + parked_flights
    matches = []
    for ev in active_events:
        ev_flights = [f for f in tracked_flights if ev["id"] in f.get("matched_events", [])]
        if ev_flights:
            countries = sorted(list({f["country_code"] for f in ev_flights}))
            parked_count = sum(1 for f in ev_flights if f.get("status") == "PARKED")
            matches.append(
                {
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
            )

    anomalies = detect_anomalies(tracked_flights, crisis_context=crisis_context)

    severity_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    all_alerts = sorted(
        matches + anomalies,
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
        f"{len(updated_history)} en historial)"
    )


if __name__ == "__main__":
    main()
