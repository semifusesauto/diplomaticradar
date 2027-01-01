const STATE_URL = "./data/state.json";

const map = new maplibregl.Map({
    container: "map",
    style: "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",
    center: [10.0, 48.0], // Centrado en Europa
    zoom: 3.8,
});

map.addControl(new maplibregl.NavigationControl(), "top-right");

let currentState = null;
let activeMarkers = [];

function clearMarkers() {
    activeMarkers.forEach((m) => m.remove());
    activeMarkers = [];
}

function formatTime(isoString) {
    if (!isoString) return "Desconocido";
    const d = new Date(isoString);
    return d.toLocaleString("es-ES", {
        day: "2-digit",
        month: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
    });
}

function buildCitation(item, generatedAt) {
    const countries = (item.countries || []).join(", ");
    const dateStr = generatedAt ? generatedAt.slice(0, 10) : "N/A";
    if (item.type === "summit_match") {
        return `[Summit Match] ${item.title} (${item.city}) — ${item.aircraft_count} official aircraft (${countries}) detected on ${dateStr}. Source: ADSB.lol (ODbL 1.0) & ${item.source_url || "Official Agenda"}.`;
    }
    return `[Anomaly] Unscheduled convergence in ${item.city} — ${item.aircraft_count} official aircraft (${countries}) within 50km on ${dateStr}. Source: ADSB.lol (ODbL 1.0). Official aircraft presence does not confirm passenger identity.`;
}

function render(state, filterType = "all") {
    clearMarkers();

    document.getElementById("last-updated").textContent = `Actualizado: ${formatTime(state.generated_at)}`;
    document.getElementById("flight-count").textContent = `${state.active_flights.length} vuelos`;
    document.getElementById("attribution").textContent = state.attribution || "ADSB.lol (ODbL 1.0)";
    document.getElementById("disclaimer").textContent = state.disclaimer || "";

    const alertsContainer = document.getElementById("alerts-list");
    alertsContainer.innerHTML = "";

    const alerts = (state.matches_and_anomalies || []).filter((item) =>
        filterType === "all" ? true : item.type === filterType
    );

    if (alerts.length === 0) {
        alertsContainer.innerHTML = `<p class="empty-state">No hay alertas para este filtro.</p>`;
    } else {
        alerts.forEach((item) => {
            const el = document.createElement("div");
            el.className = `marker-alert ${item.type}`;

            const popupHtml = `
                <strong>${item.type === "summit_match" ? "Summit Match" : "Anomalía"}</strong><br/>
                <b>${item.title || item.city}</b><br/>
                Aviones: ${item.aircraft_count} (${(item.countries || []).join(", ")})
            `;

            const marker = new maplibregl.Marker({ element: el })
                .setLngLat([item.lon, item.lat])
                .setPopup(new maplibregl.Popup({ offset: 16 }).setHTML(popupHtml))
                .addTo(map);
            activeMarkers.push(marker);

            const card = document.createElement("div");
            card.className = `card ${item.type}`;
            card.innerHTML = `
                <div class="card-title">${item.type === "summit_match" ? "🟢 " : "🔴 "}${item.title || item.city}</div>
                <div class="card-meta">
                    ${item.city} · ${item.aircraft_count} aeronave(s)<br/>
                    Países: ${(item.countries || []).join(", ")}
                </div>
                <div class="card-actions">
                    <button class="btn-copy">Copy Citation</button>
                </div>
            `;

            card.addEventListener("click", (e) => {
                if (e.target.classList.contains("btn-copy")) return;
                map.flyTo({ center: [item.lon, item.lat], zoom: 8.5, speed: 1.2 });
                marker.togglePopup();
            });

            card.querySelector(".btn-copy").addEventListener("click", () => {
                const text = buildCitation(item, state.generated_at);
                navigator.clipboard.writeText(text).then(() => {
                    const btn = card.querySelector(".btn-copy");
                    btn.textContent = "¡Copiado!";
                    setTimeout(() => (btn.textContent = "Copy Citation"), 1500);
                });
            });

            alertsContainer.appendChild(card);
        });
    }

    const flightsContainer = document.getElementById("flights-list");
    flightsContainer.innerHTML = "";

    if (state.active_flights.length === 0) {
        flightsContainer.innerHTML = `<p class="empty-state">No hay aeronaves en el aire ahora mismo.</p>`;
    } else {
        state.active_flights.forEach((f) => {
            const isMatched = f.matched_events && f.matched_events.length > 0;
            const el = document.createElement("div");
            el.className = `marker-plane ${isMatched ? "matched" : ""}`;

            const popupHtml = `
                <strong>${f.registration} (${f.country_code})</strong><br/>
                ${f.aircraft_type}<br/>
                ${f.operator}<br/>
                Alt: ${f.altitude_ft} ft · Vel: ${f.speed_kt} kt
            `;

            const marker = new maplibregl.Marker({ element: el })
                .setLngLat([f.lon, f.lat])
                .setPopup(new maplibregl.Popup({ offset: 12 }).setHTML(popupHtml))
                .addTo(map);
            activeMarkers.push(marker);

            const card = document.createElement("div");
            card.className = `card ${isMatched ? "summit_match" : ""}`;
            card.innerHTML = `
                <div class="card-title">${f.registration} · ${f.country}</div>
                <div class="card-meta">
                    ${f.aircraft_type}<br/>
                    Alt: ${f.altitude_ft} ft | Vel: ${f.speed_kt} kt
                </div>
            `;
            card.addEventListener("click", () => {
                map.flyTo({ center: [f.lon, f.lat], zoom: 9, speed: 1.2 });
                marker.togglePopup();
            });
            flightsContainer.appendChild(card);
        });
    }
}

async function loadState() {
    try {
        const res = await fetch(`${STATE_URL}?t=${Date.now()}`);
        if (!res.ok) throw new Error("No se pudo leer data/state.json");
        currentState = await res.json();
        const filter = document.getElementById("filter-select").value;
        render(currentState, filter);
    } catch (err) {
        document.getElementById("alerts-list").innerHTML =
            `<p class="empty-state">Error cargando datos: ${err.message}</p>`;
    }
}

document.getElementById("filter-select").addEventListener("change", (e) => {
    if (currentState) render(currentState, e.target.value);
});

map.on("load", loadState);