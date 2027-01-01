import json
import os
import time
import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLEET_PATH = os.path.join(BASE_DIR, "data", "fleet.json")

# Lista maestra de los Bloques 1, 2 y 3
MASTER_TARGETS = [
    # --- BLOQUE 1: UNIÓN EUROPEA ---
    # Francia (ET 60 / COTAM)
    {"registration": "F-RARF", "country": "France", "country_code": "FR", "aircraft_type": "Airbus A330-223", "operator": "Republic of France (ET 60)", "callsign_prefix": "COTAM"},
    {"registration": "F-RAFA", "country": "France", "country_code": "FR", "aircraft_type": "Dassault Falcon 7X", "operator": "Republic of France (ET 60)", "callsign_prefix": "COTAM"},
    {"registration": "F-RAFB", "country": "France", "country_code": "FR", "aircraft_type": "Dassault Falcon 7X", "operator": "Republic of France (ET 60)", "callsign_prefix": "COTAM"},
    {"registration": "F-RAFP", "country": "France", "country_code": "FR", "aircraft_type": "Dassault Falcon 900", "operator": "Republic of France (ET 60)", "callsign_prefix": "COTAM"},
    {"registration": "F-RAFC", "country": "France", "country_code": "FR", "aircraft_type": "Dassault Falcon 2000LX", "operator": "Republic of France (ET 60)", "callsign_prefix": "COTAM"},

    # Alemania (Flugbereitschaft / GAF)
    {"registration": "10+01", "country": "Germany", "country_code": "DE", "aircraft_type": "Airbus A350-900", "operator": "German Air Force (FBS)", "callsign_prefix": "GAF"},
    {"registration": "10+02", "country": "Germany", "country_code": "DE", "aircraft_type": "Airbus A350-900", "operator": "German Air Force (FBS)", "callsign_prefix": "GAF"},
    {"registration": "10+03", "country": "Germany", "country_code": "DE", "aircraft_type": "Airbus A350-900", "operator": "German Air Force (FBS)", "callsign_prefix": "GAF"},
    {"registration": "14+01", "country": "Germany", "country_code": "DE", "aircraft_type": "Bombardier Global 5000", "operator": "German Air Force (FBS)", "callsign_prefix": "GAF"},
    {"registration": "14+02", "country": "Germany", "country_code": "DE", "aircraft_type": "Bombardier Global 5000", "operator": "German Air Force (FBS)", "callsign_prefix": "GAF"},
    {"registration": "14+03", "country": "Germany", "country_code": "DE", "aircraft_type": "Bombardier Global 5000", "operator": "German Air Force (FBS)", "callsign_prefix": "GAF"},
    {"registration": "14+04", "country": "Germany", "country_code": "DE", "aircraft_type": "Bombardier Global 5000", "operator": "German Air Force (FBS)", "callsign_prefix": "GAF"},
    {"registration": "14+05", "country": "Germany", "country_code": "DE", "aircraft_type": "Bombardier Global 6000", "operator": "German Air Force (FBS)", "callsign_prefix": "GAF"},
    {"registration": "14+06", "country": "Germany", "country_code": "DE", "aircraft_type": "Bombardier Global 6000", "operator": "German Air Force (FBS)", "callsign_prefix": "GAF"},
    {"registration": "14+07", "country": "Germany", "country_code": "DE", "aircraft_type": "Bombardier Global 6000", "operator": "German Air Force (FBS)", "callsign_prefix": "GAF"},

    # España (45 Grupo / AME)
    {"registration": "T.22-1", "country": "Spain", "country_code": "ES", "aircraft_type": "Airbus A310-304", "operator": "Fuerza Aérea Española (45 Grupo)", "callsign_prefix": "AME"},
    {"registration": "T.22-2", "country": "Spain", "country_code": "ES", "aircraft_type": "Airbus A310-304", "operator": "Fuerza Aérea Española (45 Grupo)", "callsign_prefix": "AME"},
    {"registration": "T.18-1", "country": "Spain", "country_code": "ES", "aircraft_type": "Dassault Falcon 900B", "operator": "Fuerza Aérea Española (45 Grupo)", "callsign_prefix": "AME"},
    {"registration": "T.18-2", "country": "Spain", "country_code": "ES", "aircraft_type": "Dassault Falcon 900B", "operator": "Fuerza Aérea Española (45 Grupo)", "callsign_prefix": "AME"},
    {"registration": "T.18-3", "country": "Spain", "country_code": "ES", "aircraft_type": "Dassault Falcon 900B", "operator": "Fuerza Aérea Española (45 Grupo)", "callsign_prefix": "AME"},
    {"registration": "T.18-4", "country": "Spain", "country_code": "ES", "aircraft_type": "Dassault Falcon 900B", "operator": "Fuerza Aérea Española (45 Grupo)", "callsign_prefix": "AME"},
    {"registration": "T.18-5", "country": "Spain", "country_code": "ES", "aircraft_type": "Dassault Falcon 900B", "operator": "Fuerza Aérea Española (45 Grupo)", "callsign_prefix": "AME"},

    # Italia (31 Stormo / IAM)
    {"registration": "MM62174", "country": "Italy", "country_code": "IT", "aircraft_type": "Airbus A319CJ", "operator": "Aeronautica Militare (31 Stormo)", "callsign_prefix": "IAM"},
    {"registration": "MM62209", "country": "Italy", "country_code": "IT", "aircraft_type": "Airbus A319CJ", "operator": "Aeronautica Militare (31 Stormo)", "callsign_prefix": "IAM"},
    {"registration": "MM62243", "country": "Italy", "country_code": "IT", "aircraft_type": "Airbus A319CJ", "operator": "Aeronautica Militare (31 Stormo)", "callsign_prefix": "IAM"},
    {"registration": "MM62210", "country": "Italy", "country_code": "IT", "aircraft_type": "Dassault Falcon 900EX", "operator": "Aeronautica Militare (31 Stormo)", "callsign_prefix": "IAM"},
    {"registration": "MM62244", "country": "Italy", "country_code": "IT", "aircraft_type": "Dassault Falcon 900EX", "operator": "Aeronautica Militare (31 Stormo)", "callsign_prefix": "IAM"},
    {"registration": "MM62245", "country": "Italy", "country_code": "IT", "aircraft_type": "Dassault Falcon 900EX", "operator": "Aeronautica Militare (31 Stormo)", "callsign_prefix": "IAM"},

    # Países Bajos
    {"registration": "PH-GOV", "country": "Netherlands", "country_code": "NL", "aircraft_type": "Boeing 737 BBJ", "operator": "Government of the Netherlands", "callsign_prefix": "GOV"},

    # --- BLOQUE 2: TRANSATLÁNTICO ---
    # Estados Unidos (89th Airlift Wing / SAM)
    {"registration": "82-8000", "country": "United States", "country_code": "US", "aircraft_type": "Boeing VC-25A", "operator": "US Air Force (Air Force One)", "callsign_prefix": "SAM"},
    {"registration": "92-9000", "country": "United States", "country_code": "US", "aircraft_type": "Boeing VC-25A", "operator": "US Air Force (Air Force One)", "callsign_prefix": "SAM"},
    {"registration": "98-0001", "country": "United States", "country_code": "US", "aircraft_type": "Boeing C-32A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "98-0002", "country": "United States", "country_code": "US", "aircraft_type": "Boeing C-32A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "99-0003", "country": "United States", "country_code": "US", "aircraft_type": "Boeing C-32A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "99-0004", "country": "United States", "country_code": "US", "aircraft_type": "Boeing C-32A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "09-0015", "country": "United States", "country_code": "US", "aircraft_type": "Boeing C-32A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "09-0016", "country": "United States", "country_code": "US", "aircraft_type": "Boeing C-32A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "09-0017", "country": "United States", "country_code": "US", "aircraft_type": "Boeing C-32A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "01-0040", "country": "United States", "country_code": "US", "aircraft_type": "Boeing C-40B", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "01-0041", "country": "United States", "country_code": "US", "aircraft_type": "Boeing C-40B", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "02-0042", "country": "United States", "country_code": "US", "aircraft_type": "Boeing C-40B", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "05-0730", "country": "United States", "country_code": "US", "aircraft_type": "Boeing C-40C", "operator": "US Air Force (VIP)", "callsign_prefix": "SAM"},
    {"registration": "05-0932", "country": "United States", "country_code": "US", "aircraft_type": "Boeing C-40C", "operator": "US Air Force (VIP)", "callsign_prefix": "SAM"},

    # Reino Unido (No. 32 Squadron / KRH)
    {"registration": "ZZ336", "country": "United Kingdom", "country_code": "GB", "aircraft_type": "Airbus A330 Voyager", "operator": "Royal Air Force (Vespina)", "callsign_prefix": "KRH"},
    {"registration": "G-XATW", "country": "United Kingdom", "country_code": "GB", "aircraft_type": "Airbus A321neo", "operator": "UK Government", "callsign_prefix": "KRH"},
    {"registration": "G-GBNI", "country": "United Kingdom", "country_code": "GB", "aircraft_type": "Airbus A321neo", "operator": "UK Government", "callsign_prefix": "KRH"},
    {"registration": "G-ZAHS", "country": "United Kingdom", "country_code": "GB", "aircraft_type": "Dassault Falcon 900LX", "operator": "Royal Air Force", "callsign_prefix": "KRH"},
    {"registration": "G-ZABH", "country": "United Kingdom", "country_code": "GB", "aircraft_type": "Dassault Falcon 900LX", "operator": "Royal Air Force", "callsign_prefix": "KRH"},

    # --- BLOQUE 3: MEDIADORES Y ACTORES PIVOTE ---
    # Suiza
    {"registration": "T-784", "country": "Switzerland", "country_code": "CH", "aircraft_type": "Cessna 560XL", "operator": "Swiss Air Force", "callsign_prefix": "SUI"},
    {"registration": "T-785", "country": "Switzerland", "country_code": "CH", "aircraft_type": "Dassault Falcon 900EX", "operator": "Swiss Air Force", "callsign_prefix": "SUI"},
    {"registration": "T-786", "country": "Switzerland", "country_code": "CH", "aircraft_type": "Bombardier Challenger 604", "operator": "Swiss Air Force", "callsign_prefix": "SUI"},

    # Turquía
    {"registration": "TC-TRK", "country": "Turkey", "country_code": "TR", "aircraft_type": "Boeing 747-8i", "operator": "Presidency of Turkey", "callsign_prefix": "TRK"},
    {"registration": "TC-TUR", "country": "Turkey", "country_code": "TR", "aircraft_type": "Airbus A330-243", "operator": "Presidency of Turkey", "callsign_prefix": "TRK"},
    {"registration": "TC-CAN", "country": "Turkey", "country_code": "TR", "aircraft_type": "Airbus A319CJ", "operator": "Government of Turkey", "callsign_prefix": "TRK"},
    {"registration": "TC-IST", "country": "Turkey", "country_code": "TR", "aircraft_type": "Airbus A320CJ", "operator": "Government of Turkey", "callsign_prefix": "TRK"},
    {"registration": "TC-ANA", "country": "Turkey", "country_code": "TR", "aircraft_type": "Gulfstream G550", "operator": "Government of Turkey", "callsign_prefix": "TRK"},

    # Israel
    {"registration": "4X-ISR", "country": "Israel", "country_code": "IL", "aircraft_type": "Boeing 767-338ER", "operator": "State of Israel (Wing of Zion)", "callsign_prefix": "IAF"},

    # Golfo Pérsico
    {"registration": "A7-HHM", "country": "Qatar", "country_code": "QA", "aircraft_type": "Airbus A340-500", "operator": "Qatar Amiri Flight", "callsign_prefix": "QAF"},
    {"registration": "A7-HHE", "country": "Qatar", "country_code": "QA", "aircraft_type": "Boeing 747-8i", "operator": "Qatar Amiri Flight", "callsign_prefix": "QAF"},
    {"registration": "A7-MBJ", "country": "Qatar", "country_code": "QA", "aircraft_type": "Airbus A320CJ", "operator": "Qatar Amiri Flight", "callsign_prefix": "QAF"},
    {"registration": "A6-PFA", "country": "UAE", "country_code": "AE", "aircraft_type": "Boeing 787-9", "operator": "Presidential Flight UAE", "callsign_prefix": "AUH"},
    {"registration": "A6-UAE", "country": "UAE", "country_code": "AE", "aircraft_type": "Boeing 747-400", "operator": "Presidential Flight UAE", "callsign_prefix": "AUH"},
    {"registration": "HZ-HMS1", "country": "Saudi Arabia", "country_code": "SA", "aircraft_type": "Airbus A340-200", "operator": "Saudi Royal Flight", "callsign_prefix": "SVA"},
    {"registration": "HZ-HM1", "country": "Saudi Arabia", "country_code": "SA", "aircraft_type": "Boeing 747-400", "operator": "Saudi Royal Flight", "callsign_prefix": "SVA"},
# --- BLOQUE 4: G7, ASIA-PACÍFICO Y OTAN ---
    # Canadá (RCAF / CFC)
    {"registration": "15001", "country": "Canada", "country_code": "CA", "aircraft_type": "Airbus CC-150 Polaris", "operator": "Royal Canadian Air Force", "callsign_prefix": "CFC"},
    {"registration": "144617", "country": "Canada", "country_code": "CA", "aircraft_type": "Bombardier CC-144 Challenger", "operator": "Royal Canadian Air Force", "callsign_prefix": "CFC"},
    {"registration": "144618", "country": "Canada", "country_code": "CA", "aircraft_type": "Bombardier CC-144 Challenger", "operator": "Royal Canadian Air Force", "callsign_prefix": "CFC"},

    # Japón (JASDF / JAF)
    {"registration": "80-1111", "country": "Japan", "country_code": "JP", "aircraft_type": "Boeing 777-300ER", "operator": "Japan Air Self-Defense Force", "callsign_prefix": "JAF"},
    {"registration": "80-1112", "country": "Japan", "country_code": "JP", "aircraft_type": "Boeing 777-300ER", "operator": "Japan Air Self-Defense Force", "callsign_prefix": "JAF"},

    # Corea del Sur (ROKAF / KAF)
    {"registration": "22001", "country": "South Korea", "country_code": "KR", "aircraft_type": "Boeing 747-8i", "operator": "Republic of Korea Air Force", "callsign_prefix": "KAF"},

    # Australia (RAAF / ASY)
    {"registration": "A62-001", "country": "Australia", "country_code": "AU", "aircraft_type": "Boeing 737-700 BBJ", "operator": "Royal Australian Air Force", "callsign_prefix": "ASY"},
    {"registration": "A62-002", "country": "Australia", "country_code": "AU", "aircraft_type": "Boeing 737-700 BBJ", "operator": "Royal Australian Air Force", "callsign_prefix": "ASY"},

    # --- BLOQUE 5: UE EXTRA Y EUROPA DEL ESTE ---
    # Polonia (PLF)
    {"registration": "0001", "country": "Poland", "country_code": "PL", "aircraft_type": "Boeing 737-800 BBJ", "operator": "Polish Air Force", "callsign_prefix": "PLF"},
    {"registration": "0002", "country": "Poland", "country_code": "PL", "aircraft_type": "Boeing 737-800 BBJ", "operator": "Polish Air Force", "callsign_prefix": "PLF"},
    {"registration": "0003", "country": "Poland", "country_code": "PL", "aircraft_type": "Boeing 737-800 BBJ", "operator": "Polish Air Force", "callsign_prefix": "PLF"},

    # Bélgica (BAF)
    {"registration": "OO-EDA", "country": "Belgium", "country_code": "BE", "aircraft_type": "Dassault Falcon 7X", "operator": "Belgian Air Force", "callsign_prefix": "BAF"},
    {"registration": "OO-LUM", "country": "Belgium", "country_code": "BE", "aircraft_type": "Dassault Falcon 7X", "operator": "Belgian Air Force", "callsign_prefix": "BAF"},

    # Suecia (SVF)
    {"registration": "102001", "country": "Sweden", "country_code": "SE", "aircraft_type": "Gulfstream IV (S102B)", "operator": "Swedish Air Force", "callsign_prefix": "SVF"},
    {"registration": "102004", "country": "Sweden", "country_code": "SE", "aircraft_type": "Gulfstream G550 (TP102D)", "operator": "Swedish Air Force", "callsign_prefix": "SVF"},

    # República Checa (CEF)
    {"registration": "2801", "country": "Czech Republic", "country_code": "CZ", "aircraft_type": "Airbus A319CJ", "operator": "Czech Air Force", "callsign_prefix": "CEF"},
    {"registration": "3085", "country": "Czech Republic", "country_code": "CZ", "aircraft_type": "Airbus A319CJ", "operator": "Czech Air Force", "callsign_prefix": "CEF"},

    # --- BLOQUE 6: GULFSTREAM C-37 DE EE. UU. (Muy activos) ---
    {"registration": "97-0400", "country": "United States", "country_code": "US", "aircraft_type": "Gulfstream C-37A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "97-0401", "country": "United States", "country_code": "US", "aircraft_type": "Gulfstream C-37A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "99-0402", "country": "United States", "country_code": "US", "aircraft_type": "Gulfstream C-37A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "99-0404", "country": "United States", "country_code": "US", "aircraft_type": "Gulfstream C-37A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "01-0028", "country": "United States", "country_code": "US", "aircraft_type": "Gulfstream C-37A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "01-0029", "country": "United States", "country_code": "US", "aircraft_type": "Gulfstream C-37A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "01-0030", "country": "United States", "country_code": "US", "aircraft_type": "Gulfstream C-37A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "01-0065", "country": "United States", "country_code": "US", "aircraft_type": "Gulfstream C-37A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "01-0076", "country": "United States", "country_code": "US", "aircraft_type": "Gulfstream C-37A", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "06-0500", "country": "United States", "country_code": "US", "aircraft_type": "Gulfstream C-37B", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "09-0525", "country": "United States", "country_code": "US", "aircraft_type": "Gulfstream C-37B", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
    {"registration": "11-0550", "country": "United States", "country_code": "US", "aircraft_type": "Gulfstream C-37B", "operator": "US Air Force (89th AW)", "callsign_prefix": "SAM"},
]

def lookup_icao24_by_reg(registration):
    """Consulta la API pública gratuita de adsbdb para obtener el ICAO24 (mode_s)."""
    url = f"https://api.adsbdb.com/v0/aircraft/{registration}"
    try:
        resp = requests.get(url, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            mode_s = data.get("response", {}).get("aircraft", {}).get("mode_s")
            if mode_s:
                return mode_s.lower().strip()
    except Exception:
        pass
    return None


def main():
    existing_fleet = []
    if os.path.exists(FLEET_PATH):
        with open(FLEET_PATH, "r", encoding="utf-8") as f:
            existing_fleet = json.load(f)

    # Mapa por matrícula para conservar códigos que ya tenías confirmados
    existing_by_reg = {item.get("registration", "").upper(): item for item in existing_fleet}

    updated_fleet = []
    not_found = []

    print(f"Sincronizando {len(MASTER_TARGETS)} aeronaves diplomáticas...")
    for target in MASTER_TARGETS:
        reg = target["registration"].upper()
        icao24 = None

        # 1) Si ya estaba en fleet.json con icao24, lo reutilizamos
        if reg in existing_by_reg and existing_by_reg[reg].get("icao24"):
            icao24 = existing_by_reg[reg]["icao24"].lower()
            print(f"[OK - caché] {reg} -> {icao24}")
        else:
            # 2) Si no, lo buscamos automáticamente en adsbdb
            icao24 = lookup_icao24_by_reg(reg)
            if icao24:
                print(f"[OK - nuevo] {reg} -> {icao24}")
            else:
                print(f"[NO ENCONTRADO] {reg} (añadir manualmente luego si hace falta)")
                not_found.append(reg)
            time.sleep(0.2)  # Pausa corta para ser respetuosos con la API pública

        if icao24:
            entry = {
                "icao24": icao24,
                "registration": target["registration"],
                "country": target["country"],
                "country_code": target["country_code"],
                "aircraft_type": target["aircraft_type"],
                "operator": target["operator"],
                "callsign_prefix": target["callsign_prefix"],
                "status": "active",
            }
            updated_fleet.append(entry)

    with open(FLEET_PATH, "w", encoding="utf-8") as f:
        json.dump(updated_fleet, f, indent=2, ensure_ascii=False)

    print("\n--- RESUMEN ---")
    print(f"Total aeronaves guardadas en fleet.json: {len(updated_fleet)}")
    if not_found:
        print(f"Matrículas no encontradas en API ({len(not_found)}): {', '.join(not_found)}")


if __name__ == "__main__":
    main()