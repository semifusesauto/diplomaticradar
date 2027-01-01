import worker

# 1. Cargamos tu flota y tu agenda reales
fleet = worker.load_json(worker.FLEET_PATH)
agenda = worker.load_json(worker.AGENDA_PATH)

# 2. Simulamos la respuesta que nos daría ADSB.lol un día con mucho movimiento
fake_adsb_data = [
    # 2 aviones en Bruselas (deberían cruzar con tu evento de agenda.json -> summit_match)
    {"hex": fleet[0]["icao24"], "lat": 50.901, "lon": 4.484, "alt_baro": 0, "gs": 0},
    {"hex": fleet[1]["icao24"], "lat": 50.895, "lon": 4.479, "alt_baro": 1200, "gs": 140},
    # 2 aviones en Ginebra sin evento (deberían saltar como -> anomaly)
    {"hex": fleet[2]["icao24"], "lat": 46.238, "lon": 6.109, "alt_baro": 0, "gs": 0},
    {"hex": fleet[3]["icao24"], "lat": 46.232, "lon": 6.102, "alt_baro": 0, "gs": 0},
]

# 3. Sustituimos temporalmente la llamada a internet por nuestros datos falsos
worker.fetch_aircraft_positions = lambda icao_list: fake_adsb_data

# 4. Ejecutamos tu motor real
print("Ejecutando prueba de lógica con datos simulados...")
worker.main()