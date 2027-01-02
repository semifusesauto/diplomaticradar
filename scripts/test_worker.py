import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
import worker


def run_tests():
    fleet = worker.load_json(worker.FLEET_PATH, default=[])
    assert len(fleet) >= 100, "Se esperaba la flota ampliada en data/fleet.json"

    by_cc = {}
    for ac in fleet:
        by_cc.setdefault(ac["country_code"], ac)

    for required_cc in ("FR", "DE", "US", "TR", "SE", "PL", "ES", "IT"):
        assert required_cc in by_cc, f"Falta país en fleet.json: {required_cc}"

    now = datetime.now(timezone.utc)
    ts_6h = (now - timedelta(hours=6)).isoformat().replace("+00:00", "Z")
    ts_2h = (now - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
    ts_40h = (now - timedelta(hours=40)).isoformat().replace("+00:00", "Z")
    ts_35d = (now - timedelta(days=35)).isoformat().replace("+00:00", "Z")

    with tempfile.TemporaryDirectory() as tmp:
        ls_path = os.path.join(tmp, "last_seen.json")
        hist_path = os.path.join(tmp, "history.json")
        ctx_path = os.path.join(tmp, "crisis_context.json")
        state_path = os.path.join(tmp, "state.json")

        prev_last_seen = {
            # US en tierra en Ginebra hace 6h -> debe mantenerse como PARKED
            by_cc["US"]["icao24"]: {
                **{k: by_cc["US"][k] for k in ("icao24", "registration", "country", "country_code", "aircraft_type", "operator")},
                "lat": 46.238,
                "lon": 6.109,
                "altitude_ft": 0,
                "last_seen_at": ts_6h,
                "status": "ON_GROUND",
                "trail": [{"lat": 46.30, "lon": 6.20, "altitude_ft": 4200, "ts": ts_6h}],
            },
            # ES en crucero alto hace 2h -> debe descartarse
            by_cc["ES"]["icao24"]: {
                **{k: by_cc["ES"][k] for k in ("icao24", "registration", "country", "country_code", "aircraft_type", "operator")},
                "lat": 44.32,
                "lon": 2.18,
                "altitude_ft": 36000,
                "last_seen_at": ts_2h,
                "status": "IN_FLIGHT",
                "trail": [],
            },
            # IT aparcado hace 40h (> 36h) -> debe expirar
            by_cc["IT"]["icao24"]: {
                **{k: by_cc["IT"][k] for k in ("icao24", "registration", "country", "country_code", "aircraft_type", "operator")},
                "lat": 41.80,
                "lon": 12.59,
                "altitude_ft": 0,
                "last_seen_at": ts_40h,
                "status": "PARKED",
                "trail": [],
            },
        }

        prev_history = [
            {
                "id": "old-alert",
                "type": "anomaly",
                "severity": "MEDIUM",
                "title": "Expired alert",
                "first_seen_at": ts_35d,
                "last_seen_at": ts_35d,
            },
            {
                "id": "backchannel-4623-611",
                "type": "backchannel_alert",
                "severity": "CRITICAL",
                "title": "Possible Backchannel — Geneva",
                "aircraft_count": 2,
                "parked_count": 0,
                "countries": ["US"],
                "icao24_list": [by_cc["US"]["icao24"]],
                "first_seen_at": ts_2h,
                "last_seen_at": ts_2h,
            },
        ]

        crisis_ctx = {
            "updated_at": ts_2h,
            "sources": ["TestRSS"],
            "hotspots": [{"country_code": "US", "country": "United States", "mentions": 3, "score": 12, "sample_title": "US-TR talks", "sample_url": "https://example.com/talks"}],
            "active_country_pairs": [{"pair": ["TR", "US"], "mentions": 2, "score": 15, "title": "US and Turkey envoys hold ceasefire talks", "source_url": "https://example.com/talks", "published_at": ts_2h}],
            "headlines": [],
        }

        for path, payload in ((ls_path, prev_last_seen), (hist_path, prev_history), (ctx_path, crisis_ctx)):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)

        fake_adsb_data = [
            # Bruselas (evento activo NATO HQ) -> summit_match (HIGH)
            {"hex": by_cc["FR"]["icao24"], "flight": "CTM01", "lat": 50.901, "lon": 4.484, "alt_baro": "ground", "gs": 0, "track": 250},
            {"hex": by_cc["DE"]["icao24"], "flight": "GAF01", "lat": 50.895, "lon": 4.479, "alt_baro": 1200, "gs": 140, "track": 270},
            # Ginebra (hub neutral + par TR-US + US PARKED) -> backchannel_alert (CRITICAL)
            {"hex": by_cc["TR"]["icao24"], "flight": "TRK001", "lat": 46.232, "lon": 6.102, "alt_baro": 3800, "gs": 190, "track": 295},
            # Viena (hub neutral sin crisis) -> backchannel_alert (HIGH)
            {"hex": by_cc["SE"]["icao24"], "flight": "SVF01", "lat": 48.11, "lon": 16.56, "alt_baro": "ground", "gs": 0, "track": 120},
            {"hex": by_cc["PL"]["icao24"], "flight": "PLF01", "lat": 48.15, "lon": 16.52, "alt_baro": 4200, "gs": 195, "track": 110},
        ]

        orig = (worker.LAST_SEEN_PATH, worker.HISTORY_PATH, worker.CRISIS_CONTEXT_PATH, worker.STATE_PATH, worker.fetch_aircraft_positions)
        try:
            worker.LAST_SEEN_PATH = ls_path
            worker.HISTORY_PATH = hist_path
            worker.CRISIS_CONTEXT_PATH = ctx_path
            worker.STATE_PATH = state_path
            worker.fetch_aircraft_positions = lambda _: fake_adsb_data
            worker.main()
        finally:
            worker.LAST_SEEN_PATH, worker.HISTORY_PATH, worker.CRISIS_CONTEXT_PATH, worker.STATE_PATH, worker.fetch_aircraft_positions = orig

        with open(state_path, "r", encoding="utf-8") as f:
            state = json.load(f)
        with open(hist_path, "r", encoding="utf-8") as f:
            history = json.load(f)

        alerts = state["matches_and_anomalies"]
        assert len(state["active_flights"]) == 5
        assert len(state["parked_flights"]) == 1 and state["parked_flights"][0]["country_code"] == "US"
        assert len(state["parked_flights"][0]["trail"]) == 1
        assert any(a["type"] == "summit_match" and a["severity"] == "HIGH" for a in alerts)
        assert any(a["type"] == "backchannel_alert" and a["severity"] == "CRITICAL" and a["parked_count"] == 1 for a in alerts)
        assert any(a["type"] == "backchannel_alert" and a["severity"] == "HIGH" and a["hub"] == "Vienna" for a in alerts)
        assert all(h["id"] != "old-alert" for h in history), "Alertas > 30 días deben expirar"
        assert "alert_history" in state and len(state["alert_history"]) >= 3
        print("[PASS] test_worker.py: todos los escenarios (summit_match, backchannel CRITICAL/HIGH, PARKED 36h, trazas, historial 30d) OK")


if __name__ == "__main__":
    run_tests()
