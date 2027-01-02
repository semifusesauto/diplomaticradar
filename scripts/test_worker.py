import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
import worker


def run_tests():
    fleet = worker.load_json(worker.FLEET_PATH, default=[])
    assert len(fleet) >= 100, "Se esperaba la flota ampliada en data/fleet.json"
    assert {"Brussels", "Washington", "Paris", "London"}.issubset(worker.HOST_HUBS)
    configured_agenda = worker.load_json(worker.AGENDA_PATH, default=[])
    assert all(event["id"] != "nato-hq-brussels-2027" for event in configured_agenda)

    by_cc = {}
    for ac in fleet:
        by_cc.setdefault(ac["country_code"], ac)

    for required_cc in ("FR", "DE", "US", "TR", "SE", "PL", "ES", "IT"):
        assert required_cc in by_cc, f"Falta país en fleet.json: {required_cc}"

    now = datetime.now(timezone.utc)
    geneva = next(h for h in worker.NEUTRAL_HUBS if h["name"] == "Geneva")
    test_lat, test_lon = 46.0, 6.0
    test_bearing = worker.calculate_bearing(test_lat, test_lon, geneva["lat"], geneva["lon"])
    approach_test_aircraft = {
        "lat": test_lat,
        "lon": test_lon,
        "track": test_bearing,
        "baro_rate": -301,
        "geom_rate": 500,
        "gs": 120,
    }
    approach = worker.detect_approaching_hub(approach_test_aircraft)
    assert approach["approaching_hub"] == "Geneva"
    assert approach["approaching_hub_dist_km"] == round(
        worker.haversine(test_lat, test_lon, geneva["lat"], geneva["lon"]), 1
    )
    expected_eta = round(
        (worker.haversine(test_lat, test_lon, geneva["lat"], geneva["lon"]) / (120 * 1.852))
        * 60,
        1,
    )
    assert approach["approaching_hub_eta_min"] == expected_eta
    assert worker.angle_diff(359, 1) == 2
    assert worker.angle_diff(test_bearing, (test_bearing + 26) % 360) == 26
    assert worker.detect_approaching_hub({**approach_test_aircraft, "baro_rate": -300}) is None
    assert worker.detect_approaching_hub(
        {**approach_test_aircraft, "track": (test_bearing + 180) % 360}
    ) is None
    assert worker.detect_approaching_hub(
        {**approach_test_aircraft, "lat": 42.8}
    ) is None
    geom_rate_fallback = dict(approach_test_aircraft)
    geom_rate_fallback.pop("baro_rate")
    geom_rate_fallback["geom_rate"] = -301
    assert worker.detect_approaching_hub(geom_rate_fallback)["approaching_hub"] == "Geneva"

    single_approach = {
        "icao24": "singleapproach",
        "lat": test_lat,
        "lon": test_lon,
        "country_code": "ES",
        "status": "IN_FLIGHT",
        "matched_events": [],
        "approaching_hub": "Geneva",
        "approaching_hub_dist_km": approach["approaching_hub_dist_km"],
        "approaching_hub_eta_min": approach["approaching_hub_eta_min"],
    }
    silent_approach = worker.detect_anomalies(
        [single_approach],
        crisis_context={"official_statements": []},
        now=now,
    )[0]
    assert silent_approach["type"] == "hub_approach"
    assert silent_approach["official_status"] == "official_silence_48h"
    assert silent_approach["severity"] == "HIGH"
    public_approach = worker.detect_anomalies(
        [single_approach],
        crisis_context={
            "official_statements": [
                {
                    "source_type": "official_statement",
                    "countries": ["ES"],
                    "published_at": (now - timedelta(hours=2)).isoformat(),
                    "source_url": "https://example.com/official",
                }
            ]
        },
        now=now,
    )[0]
    assert public_approach["official_status"] == "public_confirmed"
    assert public_approach["severity"] == "MEDIUM"
    wide_hub_convergence = [
        {
            "icao24": "widewest",
            "lat": geneva["lat"],
            "lon": geneva["lon"] - 0.7,
            "country_code": "ES",
            "status": "IN_FLIGHT",
            "matched_events": [],
        },
        {
            "icao24": "wideeast",
            "lat": geneva["lat"],
            "lon": geneva["lon"] + 0.7,
            "country_code": "US",
            "status": "IN_FLIGHT",
            "matched_events": [],
        },
    ]
    assert worker.haversine(
        wide_hub_convergence[0]["lat"],
        wide_hub_convergence[0]["lon"],
        wide_hub_convergence[1]["lat"],
        wide_hub_convergence[1]["lon"],
    ) > worker.ANOMALY_RADIUS_KM
    public_cluster = worker.detect_anomalies(
        wide_hub_convergence,
        crisis_context={
            "official_statements": [
                {
                    "source_type": "official_statement",
                    "countries": ["ES"],
                    "published_at": (now - timedelta(hours=2)).isoformat(),
                    "source": "Spain Ministry",
                    "title": "Public diplomatic talks",
                    "source_url": "https://example.com/official",
                }
            ]
        },
        now=now,
    )[0]
    assert public_cluster["type"] == "summit_match"
    assert public_cluster["official_status"] == "public_confirmed"
    assert public_cluster["severity"] == "LOW"

    baseline_flight = {"icao24": "testicao", "lat": 46.0, "lon": 6.0}
    baseline = {}
    worker.update_hub_baseline(
        baseline,
        [baseline_flight],
        now,
        now.isoformat().replace("+00:00", "Z"),
    )
    assert baseline_flight["novel_hub"] is True
    repeat_poll_time = now + timedelta(hours=1)
    worker.update_hub_baseline(
        baseline,
        [baseline_flight],
        repeat_poll_time,
        repeat_poll_time.isoformat().replace("+00:00", "Z"),
    )
    assert baseline_flight["novel_hub"] is True
    assert baseline["testicao"]["Geneva"]["count"] == 1
    second_episode_time = now + timedelta(hours=14)
    worker.update_hub_baseline(
        baseline,
        [baseline_flight],
        second_episode_time,
        second_episode_time.isoformat().replace("+00:00", "Z"),
    )
    assert baseline["testicao"]["Geneva"]["count"] == 2
    assert baseline_flight["novel_hub"] is True
    third_episode_time = now + timedelta(hours=27)
    worker.update_hub_baseline(
        baseline,
        [baseline_flight],
        third_episode_time,
        third_episode_time.isoformat().replace("+00:00", "Z"),
    )
    assert baseline["testicao"]["Geneva"]["count"] == 3
    assert baseline_flight["novel_hub"] is False
    expired_baseline = {
        "testicao": {
            "Geneva": {
                "count": 10,
                "last_seen": (now - timedelta(days=91)).isoformat().replace("+00:00", "Z"),
            }
        }
    }
    worker.update_hub_baseline(
        expired_baseline,
        [baseline_flight],
        now,
        now.isoformat().replace("+00:00", "Z"),
    )
    assert expired_baseline["testicao"]["Geneva"]["count"] == 1
    brussels = worker.HOST_HUBS["Brussels"]
    host_visit_flight = {
        "icao24": "hostvisitor",
        "country_code": "TR",
        "country": "Turkey",
        "lat": brussels["lat"],
        "lon": brussels["lon"],
        "on_ground": True,
    }
    host_baseline = {
        "hostvisitor": {
            "Brussels": {
                "count": 3,
                "last_seen": now.isoformat().replace("+00:00", "Z"),
            }
        }
    }
    worker.update_hub_baseline(
        host_baseline,
        [host_visit_flight],
        now,
        now.isoformat().replace("+00:00", "Z"),
    )
    assert host_baseline["hostvisitor"]["Brussels"]["count"] == 3
    assert host_visit_flight["baseline_hub"] == "Brussels"
    assert host_visit_flight["novel_hub"] is False
    hot_host_visit = worker.detect_unannounced_host_visits(
        [host_visit_flight],
        crisis_context={
            "active_country_pairs": [
                {
                    "pair": ["EU", "TR"],
                    "score": 22,
                    "title": "EU and Turkey hold unannounced talks",
                    "source_url": "https://example.com/hot-pair",
                }
            ],
            "official_statements": [],
        },
        baseline=host_baseline,
        now=now,
    )[0]
    assert hot_host_visit["type"] == "unannounced_host_visit"
    assert hot_host_visit["severity"] == "HIGH"
    assert hot_host_visit["virtual_pair"] == ["TR", "EU"]
    assert hot_host_visit["host_hub"] == "Brussels"
    assert hot_host_visit["is_hot_pair"] is True
    assert hot_host_visit["official_silence_48h"] is True

    non_hot_baseline = {
        "hostvisitor": {
            "Brussels": {
                "count": 4,
                "last_seen": now.isoformat().replace("+00:00", "Z"),
            }
        }
    }
    non_hot_host_visit = worker.detect_unannounced_host_visits(
        [host_visit_flight],
        crisis_context={"active_country_pairs": [], "official_statements": []},
        baseline=non_hot_baseline,
        now=now,
    )[0]
    assert non_hot_host_visit["severity"] == "MEDIUM"
    assert non_hot_host_visit["novel_hub"] is False

    novel_host_flight = dict(host_visit_flight, icao24="novelvisitor", country_code="IL")
    novel_host_baseline = worker.update_hub_baseline(
        {},
        [novel_host_flight],
        now,
        now.isoformat().replace("+00:00", "Z"),
    )
    novel_host_visit = worker.detect_unannounced_host_visits(
        [novel_host_flight],
        crisis_context={"active_country_pairs": [], "official_statements": []},
        baseline=novel_host_baseline,
        now=now,
    )[0]
    assert novel_host_visit["severity"] == "HIGH"
    assert novel_host_visit["novel_hub"] is True

    eu_host_flight = dict(host_visit_flight, icao24="euvisitor", country_code="FR")
    eu_no_trigger = worker.detect_unannounced_host_visits(
        [eu_host_flight],
        crisis_context={"active_country_pairs": [], "official_statements": []},
        baseline={
            "euvisitor": {
                "Brussels": {
                    "count": 4,
                    "last_seen": now.isoformat().replace("+00:00", "Z"),
                }
            }
        },
        now=now,
    )
    assert eu_no_trigger == []

    official_host_visit = worker.detect_unannounced_host_visits(
        [host_visit_flight],
        crisis_context={
            "active_country_pairs": [
                {"pair": ["EU", "TR"], "score": 22, "title": "Talks"}
            ],
            "official_statements": [
                {
                    "source_type": "official_statement",
                    "countries": ["NATO"],
                    "published_at": (now - timedelta(hours=2)).isoformat(),
                }
            ],
        },
        baseline=host_baseline,
        now=now,
    )
    assert official_host_visit == []

    washington_visitor = {
        "icao24": "washvisitor",
        "country_code": "TR",
        "country": "Turkey",
        "lat": worker.HOST_HUBS["Washington"]["lat"],
        "lon": worker.HOST_HUBS["Washington"]["lon"],
    }
    washington_no_trigger = worker.detect_unannounced_host_visits(
        [washington_visitor],
        crisis_context={"active_country_pairs": [], "official_statements": []},
        baseline={
            "washvisitor": {
                "Washington": {
                    "count": 4,
                    "last_seen": now.isoformat().replace("+00:00", "Z"),
                }
            }
        },
        now=now,
    )
    assert washington_no_trigger == []

    session_iso = now.isoformat().replace("+00:00", "Z")
    ground_session = worker.update_flight_sessions(
        {},
        [
            {
                "icao24": "sessiontest",
                "lat": 46.0,
                "lon": 6.0,
                "alt_baro": "ground",
                "on_ground": True,
            }
        ],
        now,
        session_iso,
    )
    takeoff_time = now + timedelta(minutes=1)
    takeoff_iso = takeoff_time.isoformat().replace("+00:00", "Z")
    airborne_flight = {
        "icao24": "sessiontest",
        "lat": 46.1,
        "lon": 6.1,
        "alt_baro": 5000,
        "on_ground": False,
    }
    ground_takeoff = worker.update_flight_sessions(
        ground_session,
        [airborne_flight],
        takeoff_time,
        takeoff_iso,
    )
    assert airborne_flight["takeoff_type"] == "confirmed"
    assert airborne_flight["takeoff_time"] == takeoff_iso
    ongoing_flight = dict(airborne_flight)
    ongoing_time = now + timedelta(minutes=11)
    ongoing_sessions = worker.update_flight_sessions(
        ground_takeoff,
        [ongoing_flight],
        ongoing_time,
        ongoing_time.isoformat().replace("+00:00", "Z"),
    )
    assert ongoing_flight["takeoff_time"] == takeoff_iso
    assert ongoing_flight["flight_duration_min"] == 10.0
    closed_sessions = worker.update_flight_sessions(
        ongoing_sessions,
        [
            {
                "icao24": "sessiontest",
                "lat": 46.2,
                "lon": 6.2,
                "alt_baro": "ground",
                "on_ground": True,
            }
        ],
        now + timedelta(minutes=12),
        (now + timedelta(minutes=12)).isoformat().replace("+00:00", "Z"),
    )
    assert closed_sessions["sessiontest"]["active"] is False
    expired_sessions = worker.update_flight_sessions(
        ground_takeoff,
        [],
        now + timedelta(minutes=32),
        (now + timedelta(minutes=32)).isoformat().replace("+00:00", "Z"),
    )
    assert expired_sessions["sessiontest"]["active"] is False
    reappeared_flight = dict(airborne_flight)
    worker.update_flight_sessions(
        expired_sessions,
        [reappeared_flight],
        now + timedelta(minutes=33),
        (now + timedelta(minutes=33)).isoformat().replace("+00:00", "Z"),
    )
    assert reappeared_flight["takeoff_type"] == "first_seen_airborne"
    dark_altitude_flight = {
        "icao24": "darklow",
        "lat": 0.0,
        "lon": -100.0,
        "alt_baro": 8000,
        "baro_rate": -400,
        "last_seen_at": now.isoformat().replace("+00:00", "Z"),
    }
    low_altitude_parked, _ = worker.detect_went_dark_flights(
        {"active_flights": [dark_altitude_flight]},
        [],
        [],
        {},
        now,
    )
    assert low_altitude_parked[0]["dark_reason"] == "possible_landing"

    ts_6h = (now - timedelta(hours=6)).isoformat().replace("+00:00", "Z")
    ts_2h = (now - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
    ts_40h = (now - timedelta(hours=40)).isoformat().replace("+00:00", "Z")
    ts_35d = (now - timedelta(days=35)).isoformat().replace("+00:00", "Z")

    with tempfile.TemporaryDirectory() as tmp:
        ls_path = os.path.join(tmp, "last_seen.json")
        hist_path = os.path.join(tmp, "history.json")
        agenda_path = os.path.join(tmp, "agenda.json")
        ctx_path = os.path.join(tmp, "crisis_context.json")
        state_path = os.path.join(tmp, "state.json")
        baseline_path = os.path.join(tmp, "baseline.json")
        sessions_path = os.path.join(tmp, "flight_sessions.json")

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

        prev_state = {
            "generated_at": ts_2h,
            "active_flights": [
                {
                    "icao24": by_cc["CA"]["icao24"],
                    "registration": by_cc["CA"]["registration"],
                    "callsign": "CAF01",
                    "country": by_cc["CA"]["country"],
                    "country_code": "CA",
                    "aircraft_type": by_cc["CA"]["aircraft_type"],
                    "operator": by_cc["CA"]["operator"],
                    "lat": 46.2381,
                    "lon": 6.1090,
                    "altitude_ft": 18000,
                    "alt_baro": 18000,
                    "baro_rate": -100,
                    "gs": 250,
                    "squawk": "7600",
                    "emergency_squawk": True,
                    "last_seen_at": ts_2h,
                    "status": "IN_FLIGHT",
                }
            ],
        }

        for path, payload in (
            (ls_path, prev_last_seen),
            (hist_path, prev_history),
            (ctx_path, crisis_ctx),
            (state_path, prev_state),
            (
                agenda_path,
                [
                    {
                        "id": "test-public-meeting",
                        "title": "Test public meeting",
                        "city": "Brussels",
                        "lat": worker.HOST_HUBS["Brussels"]["lat"],
                        "lon": worker.HOST_HUBS["Brussels"]["lon"],
                        "date_start": (now - timedelta(days=1)).isoformat(),
                        "date_end": (now + timedelta(days=1)).isoformat(),
                        "source_url": "https://example.com/public-meeting",
                    }
                ],
            ),
        ):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)

        fake_adsb_data = [
            # Bruselas (evento público de prueba con fechas) -> summit_match (HIGH)
            {"hex": by_cc["FR"]["icao24"], "flight": "CTM01", "lat": 50.901, "lon": 4.484, "alt_baro": "ground", "gs": 0, "track": 250},
            {"hex": by_cc["DE"]["icao24"], "flight": "GAF01", "lat": 50.895, "lon": 4.479, "alt_baro": 1200, "gs": 140, "track": 270},
            # Ginebra (hub neutral + par TR-US + US PARKED) -> backchannel_alert (CRITICAL)
            {"hex": by_cc["TR"]["icao24"], "flight": "TRK001", "lat": 46.232, "lon": 6.102, "alt_baro": 3800, "alt_geom": 4100, "gs": 190, "tas": 195, "ias": 186, "mach": 0.34, "wd": 260, "ws": 10, "oat": -4, "track": 35, "true_heading": 36, "mag_heading": 34, "nav_altitude_mcp": 5000, "nav_heading": 35, "nav_qnh": 1013.2, "baro_rate": -400, "geom_rate": -380, "squawk": "7700", "emergency": 1, "category": "A3", "dbFlags": 1, "rssi": -18.5, "seen": 0.2, "nic": 8, "nac_p": 9, "sil": 3},
            # Viena (hub neutral sin crisis) -> backchannel_alert (HIGH)
            {"hex": by_cc["SE"]["icao24"], "flight": "SVF01", "lat": 48.11, "lon": 16.56, "alt_baro": "ground", "gs": 0, "track": 120},
            {"hex": by_cc["PL"]["icao24"], "flight": "PLF01", "lat": 48.15, "lon": 16.52, "alt_baro": 4200, "gs": 195, "track": 110},
        ]

        orig = (
            worker.LAST_SEEN_PATH,
            worker.HISTORY_PATH,
            worker.AGENDA_PATH,
            worker.CRISIS_CONTEXT_PATH,
            worker.STATE_PATH,
            worker.BASELINE_PATH,
            worker.FLIGHT_SESSIONS_PATH,
            worker.fetch_aircraft_positions,
        )
        try:
            worker.LAST_SEEN_PATH = ls_path
            worker.HISTORY_PATH = hist_path
            worker.AGENDA_PATH = agenda_path
            worker.CRISIS_CONTEXT_PATH = ctx_path
            worker.STATE_PATH = state_path
            worker.BASELINE_PATH = baseline_path
            worker.FLIGHT_SESSIONS_PATH = sessions_path
            worker.fetch_aircraft_positions = lambda _: fake_adsb_data
            worker.main()
        finally:
            (
                worker.LAST_SEEN_PATH,
                worker.HISTORY_PATH,
                worker.AGENDA_PATH,
                worker.CRISIS_CONTEXT_PATH,
                worker.STATE_PATH,
                worker.BASELINE_PATH,
                worker.FLIGHT_SESSIONS_PATH,
                worker.fetch_aircraft_positions,
            ) = orig

        with open(state_path, "r", encoding="utf-8") as f:
            state = json.load(f)
        with open(hist_path, "r", encoding="utf-8") as f:
            history = json.load(f)
        with open(baseline_path, "r", encoding="utf-8") as f:
            baseline_data = json.load(f)
        with open(sessions_path, "r", encoding="utf-8") as f:
            session_data = json.load(f)

        alerts = state["matches_and_anomalies"]
        assert len(state["active_flights"]) == 5
        assert len(state["parked_flights"]) == 2
        host_visit_alerts = [
            alert for alert in alerts if alert["type"] == "unannounced_host_visit"
        ]
        assert len(host_visit_alerts) == 2
        assert all(
            alert["official_status"] == "official_silence_48h"
            and alert["host_hub"] == "Brussels"
            and alert["novel_hub"] is True
            for alert in host_visit_alerts
        )
        host_visit_history = [
            alert
            for alert in state["alert_history"]
            if alert["type"] == "unannounced_host_visit"
        ]
        assert len(host_visit_history) == 2
        assert all(alert["virtual_pair"] and alert["host_hub"] == "Brussels" for alert in host_visit_history)
        assert next(f for f in state["parked_flights"] if f["country_code"] == "US")["trail"]
        dark_flight = next(f for f in state["parked_flights"] if f["country_code"] == "CA")
        assert dark_flight["went_dark_near_hub"] is True
        assert dark_flight["dark_reason"] == "possible_landing"
        assert dark_flight["last_seen_at"] == ts_2h
        assert dark_flight["squawk"] == "7600" and dark_flight["emergency_squawk"] is True
        approaching_flight = next(f for f in state["active_flights"] if f["country_code"] == "TR")
        assert approaching_flight["approaching_hub"] == "Geneva"
        assert approaching_flight["approaching_hub_dist_km"] is not None
        assert approaching_flight["approaching_hub_eta_min"] is not None
        assert approaching_flight["squawk"] == "7700"
        assert approaching_flight["emergency_squawk"] is True
        assert approaching_flight["novel_hub"] is True
        assert approaching_flight["tas"] == 195
        assert approaching_flight["ias"] == 186
        assert approaching_flight["alt_geom"] == 4100
        assert approaching_flight["nav_altitude_mcp"] == 5000
        assert approaching_flight["nav_qnh"] == 1013.2
        assert approaching_flight["emergency"] == 1
        assert approaching_flight["category"] == "A3"
        assert approaching_flight["dbFlags"] == 1
        assert approaching_flight["rssi"] == -18.5
        assert approaching_flight["seen"] == 0.2
        assert approaching_flight["nic"] == 8
        assert approaching_flight["nac_p"] == 9
        assert approaching_flight["sil"] == 3
        assert approaching_flight["takeoff_type"] == "first_seen_airborne"
        assert approaching_flight["takeoff_time"]
        assert approaching_flight["flight_duration_min"] >= 0
        assert set(worker.ADSB_TELEMETRY_FIELDS).issubset(approaching_flight)
        assert session_data[approaching_flight["icao24"]]["active"] is True
        ground_flight = next(f for f in state["active_flights"] if f["country_code"] == "FR")
        assert ground_flight["tas"] is None
        assert ground_flight["dbFlags"] is None
        assert baseline_data[approaching_flight["icao24"]]["Geneva"]["count"] == 1
        assert next(f for f in state["active_flights"] if f["country_code"] == "FR")["approaching_hub"] is None
        assert any(a["type"] == "summit_match" and a["severity"] == "HIGH" for a in alerts)
        assert any(a["type"] == "backchannel_alert" and a["severity"] == "CRITICAL" and a["parked_count"] >= 1 for a in alerts)
        vienna_alert = next(a for a in alerts if a.get("hub") == "Vienna")
        assert vienna_alert["official_status"] == "official_silence_48h"
        assert vienna_alert["severity"] == "CRITICAL" and vienna_alert["novel_hub"] is True
        silent_alert = next(a for a in alerts if a.get("hub") == "Geneva")
        assert silent_alert["official_statement_status"] == "silent_48h"
        assert silent_alert["official_silence_bonus"] > 0 and silent_alert["score"] > 45

        public_context = dict(crisis_ctx)
        public_context["official_statements"] = [
            {
                "title": "US and Turkey announce ceasefire talks",
                "source": "US State Department",
                "source_type": "official_statement",
                "source_url": "https://example.com/official",
                "published_at": ts_2h,
                "countries": ["TR", "US"],
            }
        ]
        public_alerts = worker.detect_anomalies(
            state["active_flights"] + state["parked_flights"],
            crisis_context=public_context,
            now=now,
        )
        public_match = next(a for a in public_alerts if a.get("hub") == "Geneva")
        assert public_match["type"] == "summit_match" and public_match["severity"] == "MEDIUM"
        assert public_match["official_status"] == "public_confirmed"
        assert public_match["source_url"] == "https://example.com/official"
        public_context["official_statements"][0]["published_at"] = ts_35d
        stale_alerts = worker.detect_anomalies(
            state["active_flights"] + state["parked_flights"],
            crisis_context=public_context,
            now=now,
        )
        stale_match = next(a for a in stale_alerts if a.get("hub") == "Geneva")
        assert stale_match["type"] == "backchannel_alert"
        assert all(h["id"] != "old-alert" for h in history), "Alertas > 30 días deben expirar"
        assert "alert_history" in state and len(state["alert_history"]) >= 3
        print("[PASS] test_worker.py: aproximación a hubs, alertas, vuelos estacionados, trazas e historial OK")


if __name__ == "__main__":
    run_tests()
