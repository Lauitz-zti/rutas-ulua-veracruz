let map;
let capaRutas;
let capaCaminata;
let capaRecargas;
let marcadorUsuario = null;
let marcadorDestino = null;
let usuarioCoords = null;
let destinoCoords = null;
let paradasCache = [];
let tramosRutaActual = [];
let rutasAgrupadas = {};
let sentidoActual = "IDA";
let modoBloqueoMapa = false;
let bloqueosCoords = [];
let capaBloqueos = null;

document.addEventListener("DOMContentLoaded", () => {
    map = L.map("mapa").setView([19.1650, -96.1450], 13);

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: '&copy; OpenStreetMap contributors'
    }).addTo(map);

    capaRutas = L.layerGroup().addTo(map);
    capaCaminata = L.layerGroup().addTo(map);
    capaRecargas = L.layerGroup().addTo(map);
    capaBloqueos = L.layerGroup().addTo(map);

    const ahora = new Date();
    const hh = String(ahora.getHours()).padStart(2, "0");
    const mm = String(ahora.getMinutes()).padStart(2, "0");
    const inputHora = document.getElementById("hora-salida");
    if (inputHora) inputHora.value = `${hh}:${mm}`;

    map.on("click", (e) => {
        if (modoBloqueoMapa) {
            agregarBloqueoEnMapa(e.latlng.lat, e.latlng.lng);
            return;
        }
        if (!usuarioCoords || (usuarioCoords && destinoCoords)) {
            if (marcadorDestino) {
                map.removeLayer(marcadorDestino);
                marcadorDestino = null;
            }
            destinoCoords = null;
            fijarUbicacionUsuario(e.latlng.lat, e.latlng.lng);
        } else {
            fijarUbicacionDestino(e.latlng.lat, e.latlng.lng);
            calcularRuta();
        }
    });

    cargarCatalogoRutas();
    cargarParadasCache();
    cargarPuntosRecarga();
});

function limpiarCapas() {
    capaRutas.clearLayers();
    capaCaminata.clearLayers();
}

function limpiarSeleccionViaje() {
    usuarioCoords = null;
    destinoCoords = null;
    tramosRutaActual = [];
    if (marcadorUsuario) { map.removeLayer(marcadorUsuario); marcadorUsuario = null; }
    if (marcadorDestino) { map.removeLayer(marcadorDestino); marcadorDestino = null; }
    limpiarCapas();

    const estado = document.getElementById("estado-gps");
    if (estado) estado.innerHTML = "1.er clic en el mapa: <strong>Origen</strong> · 2.º clic: <strong>Destino</strong>";
    const res = document.getElementById("resultado");
    if (res) res.textContent = "Puntos limpiados. Haz clic en el mapa o elige una parada.";
}

function distanciaMetros(lat1, lon1, lat2, lon2) {
    const R = 6371000;
    const dLat = (lat2 - lat1) * Math.PI / 180;
    const dLon = (lon2 - lon1) * Math.PI / 180;
    const a = Math.sin(dLat / 2) ** 2 +
              Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) *
              Math.sin(dLon / 2) ** 2;
    return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

function paradaLegalMasCercana(lat, lng) {
    if (!paradasCache.length) return null;
    let mejor = null;
    let minD = Infinity;
    paradasCache.forEach(p => {
        const d = distanciaMetros(lat, lng, p.lat, p.lng);
        if (d < minD) {
            minD = d;
            mejor = { ...p, distancia_m: Math.round(d) };
        }
    });
    return mejor;
}

async function obtenerCaminoPeatonal(origen, destino) {
    try {
        const res = await fetch(`/api/caminar?lat1=${origen[0]}&lng1=${origen[1]}&lat2=${destino[0]}&lng2=${destino[1]}`);
        if (res.ok) {
            const data = await res.json();
            if (data.coords && data.coords.length > 2) return data;
        }
    } catch (_) {}

    const urls = [
        `https://routing.openstreetmap.de/routed-foot/route/v1/foot/${origen[1]},${origen[0]};${destino[1]},${destino[0]}?overview=full&geometries=geojson`,
        `https://router.project-osrm.org/route/v1/driving/${origen[1]},${origen[0]};${destino[1]},${destino[0]}?overview=full&geometries=geojson`
    ];
    for (const url of urls) {
        try {
            const res = await fetch(url);
            const data = await res.json();
            if (data.routes && data.routes.length > 0) {
                const ruta = data.routes[0];
                const dist_m = Math.round(ruta.distance);
                return {
                    coords: ruta.geometry.coordinates.map(c => [c[1], c[0]]),
                    distancia_m: dist_m,
                    duracion_min: Math.max(1, Math.round((dist_m / 1000 / 4.5) * 60))
                };
            }
        } catch (_) {}
    }

    const d = Math.round(distanciaMetros(origen[0], origen[1], destino[0], destino[1]));
    return {
        coords: [origen, destino],
        distancia_m: d,
        duracion_min: Math.max(1, Math.round((d / 1000 / 4.5) * 60))
    };
}

async function dibujarCaminoAParadaCercana(lat, lng, parada) {
    capaCaminata.clearLayers();
    if (!parada || parada.distancia_m < 15) return null;
    const camino = await obtenerCaminoPeatonal([lat, lng], [parada.lat, parada.lng]);

    L.polyline(camino.coords, {
        color: "#10b981",
        weight: 5,
        opacity: 0.9,
        dashArray: "8, 8",
        lineCap: "round"
    }).bindPopup(`<strong>Camino a pie a parada:</strong> ${parada.nombre}<br>${camino.distancia_m} m (~${camino.duracion_min} min)`)
      .addTo(capaCaminata);

    L.circleMarker([parada.lat, parada.lng], {
        radius: 7,
        fillColor: "#38bdf8",
        color: "#0f172a",
        weight: 2,
        fillOpacity: 1
    }).bindPopup(`<strong>Parada legal más cercana:</strong><br>${parada.nombre} (${camino.distancia_m} m)`)
      .addTo(capaCaminata);

    return camino;
}

function extraerCoordsTramo(polilinea, fallbackOrigen, fallbackDestino) {
    if (Array.isArray(polilinea) && polilinea.length >= 2) return polilinea;
    if (typeof polilinea === "string" && polilinea.trim().startsWith("[")) {
        try {
            const parsed = JSON.parse(polilinea);
            if (Array.isArray(parsed) && parsed.length >= 2) return parsed;
        } catch (_) {}
    }
    return [fallbackOrigen, fallbackDestino];
}

function dibujarPolilineaConContorno(coords, color, grosor = 5) {
    if (!coords || coords.length < 2) return;
    if (color && color.toLowerCase() === "#ffffff") {
        L.polyline(coords, {
            color: "#1e293b",
            weight: grosor + 3,
            opacity: 0.9,
            lineCap: "round"
        }).addTo(capaRutas);
    }
    L.polyline(coords, {
        color: color || "#0ea5e9",
        weight: grosor,
        opacity: 0.95,
        lineCap: "round"
    }).addTo(capaRutas);
}

function actualizarEtiquetaSaldo() {
    const metodo = document.getElementById("metodo-pago")?.value || "tarjeta";
    const lbl = document.getElementById("lbl-saldo");
    if (lbl) {
        lbl.textContent = metodo === "efectivo" ? "Efectivo disponible ($)" : "Saldo tarjeta ($)";
    }
}

async function cargarPuntosRecarga() {
    try {
        const res = await fetch("/api/recargas");
        const puntos = await res.json();
        capaRecargas.clearLayers();
        puntos.forEach(pt => {
            L.circleMarker([pt.lat, pt.lng], {
                radius: 6,
                fillColor: "#f59e0b",
                color: "#0f172a",
                weight: 2,
                fillOpacity: 0.95
            })
            .bindPopup(`<strong>Punto de Recarga Ulúa</strong><br>${pt.nombre}`)
            .addTo(capaRecargas);
        });
    } catch (_) {}
}

function togglePuntosRecarga() {
    const chk = document.getElementById("ver-recargas");
    if (chk && chk.checked) capaRecargas.addTo(map);
    else map.removeLayer(capaRecargas);
}

async function cargarCatalogoRutas() {
    const res = await fetch("/api/rutas");
    const data = await res.json();
    const selLinea = document.getElementById("select-linea");
    if (selLinea) selLinea.innerHTML = `<option value="">-- Elige una ruta Ulúa --</option>`;
    rutasAgrupadas = {};

    data.rutas.forEach(r => {
        const partes = r.codigo.split("_");
        const base = `${partes[0]}_${partes[1]}`;
        const sentido = partes[2] || "IDA";
        if (!rutasAgrupadas[base]) rutasAgrupadas[base] = {};
        rutasAgrupadas[base][sentido] = r;
    });

    Object.entries(rutasAgrupadas).forEach(([base, sentidos]) => {
        const num = parseInt(base.split("_")[1]);
        const ida = sentidos.IDA || sentidos.REGRESO;
        const p1 = ida.paradas[0]?.nombre || "";
        const p2 = ida.paradas[ida.paradas.length - 1]?.nombre || "";
        selLinea.add(new Option(`Ulúa ${num}: ${p1} ↔ ${p2}`, base));
    });
}

function cambiarSentido(nuevoSentido) {
    sentidoActual = nuevoSentido;
    document.getElementById("btn-ida")?.classList.toggle("activo", nuevoSentido === "IDA");
    document.getElementById("btn-regreso")?.classList.toggle("activo", nuevoSentido === "REGRESO");
    seleccionarLineaDesdeBox();
}

function seleccionarLineaDesdeBox() {
    const base = document.getElementById("select-linea")?.value;
    if (!base || !rutasAgrupadas[base]) {
        cerrarParadasRuta();
        return;
    }
    const ruta = rutasAgrupadas[base][sentidoActual] || rutasAgrupadas[base].IDA || rutasAgrupadas[base].REGRESO;
    if (ruta) seleccionarRutaCompleta(ruta);
}

function cerrarParadasRuta() {
    document.getElementById("panel-paradas-ruta")?.classList.add("oculto");
}

function seleccionarRutaCompleta(ruta) {
    limpiarCapas();
    const coordsRuta = [];

    if (ruta.tramos && ruta.tramos.length > 0) {
        ruta.tramos.forEach((t, idx) => {
            const pts = extraerCoordsTramo(t.polilinea, t.origen, t.destino);
            if (idx === 0) coordsRuta.push(...pts);
            else coordsRuta.push(...pts.slice(1));
        });
    } else {
        ruta.paradas.forEach(p => coordsRuta.push([p.lat, p.lng]));
    }

    dibujarPolilineaConContorno(coordsRuta, ruta.color, 6);

    const marcadoresParadas = {};
    if (ruta.paradas && ruta.paradas.length > 0) {
        ruta.paradas.forEach((p, idx) => {
            const esInicio = idx === 0;
            const esFin = idx === ruta.paradas.length - 1;
            const m = L.circleMarker([p.lat, p.lng], {
                radius: (esInicio || esFin) ? 7 : 5,
                fillColor: esInicio ? "#22c55e" : (esFin ? "#ef4444" : "#ffffff"),
                color: (esInicio || esFin) ? "#fff" : (ruta.color || "#0ea5e9"),
                weight: 2,
                fillOpacity: 1
            }).bindPopup(`<strong>${idx + 1}. ${p.nombre}</strong><br><small>${ruta.nombre} (${sentidoActual})</small>`)
              .addTo(capaRutas);
            marcadoresParadas[idx] = m;
        });
    }

    if (coordsRuta.length > 0) {
        map.fitBounds(coordsRuta, { padding: [40, 40] });
    }

    const panelParadas = document.getElementById("panel-paradas-ruta");
    const titulo = document.getElementById("titulo-paradas-ruta");
    const lista = document.getElementById("lista-paradas-ruta");

    if (panelParadas && titulo && lista) {
        panelParadas.classList.remove("oculto");
        titulo.textContent = `${ruta.nombre} · ${sentidoActual} (${ruta.paradas.length} paradas)`;
        lista.innerHTML = "";

        ruta.paradas.forEach((p, idx) => {
            const item = document.createElement("div");
            item.className = "parada-item";

            const spanNombre = document.createElement("span");
            spanNombre.className = "parada-nombre";
            spanNombre.textContent = `${idx + 1}. ${p.nombre}`;
            spanNombre.onclick = () => {
                map.setView([p.lat, p.lng], 16);
                marcadoresParadas[idx]?.openPopup();
            };

            const acciones = document.createElement("div");
            acciones.className = "acciones-parada";

            const btnOrig = document.createElement("button");
            btnOrig.className = "btn-mini btn-orig";
            btnOrig.textContent = "Origen";
            btnOrig.onclick = () => {
                fijarUbicacionUsuario(p.lat, p.lng, p.nombre);
                if (destinoCoords) calcularRuta();
            };

            const btnDest = document.createElement("button");
            btnDest.className = "btn-mini btn-dest";
            btnDest.textContent = "Destino";
            btnDest.onclick = () => {
                fijarUbicacionDestino(p.lat, p.lng, p.nombre);
                if (usuarioCoords) calcularRuta();
            };

            acciones.appendChild(btnOrig);
            acciones.appendChild(btnDest);
            item.appendChild(spanNombre);
            item.appendChild(acciones);
            lista.appendChild(item);
        });
    }
}

async function cargarParadasCache() {
    const res = await fetch("/api/paradas");
    const data = await res.json();
    paradasCache = data.paradas || [];
}

function usarGPSNavegador() {
    const estado = document.getElementById("estado-gps");
    if (!navigator.geolocation) {
        estado.textContent = "GPS no soportado";
        return;
    }
    estado.textContent = "Buscando GPS...";
    navigator.geolocation.getCurrentPosition(
        (pos) => {
            fijarUbicacionUsuario(pos.coords.latitude, pos.coords.longitude, "Mi ubicación GPS");
            if (destinoCoords) calcularRuta();
        },
        () => { estado.textContent = "Permiso denegado. Haz clic en el mapa."; },
        { enableHighAccuracy: true, timeout: 8000 }
    );
}

async function fijarUbicacionUsuario(lat, lng, etiqueta = null) {
    usuarioCoords = [lat, lng];
    const cercana = paradaLegalMasCercana(lat, lng);

    if (marcadorUsuario) map.removeLayer(marcadorUsuario);
    marcadorUsuario = L.circleMarker([lat, lng], {
        radius: 8, fillColor: "#22c55e", color: "#0f172a", weight: 2, fillOpacity: 1
    }).addTo(map);

    const camino = await dibujarCaminoAParadaCercana(lat, lng, cercana);
    const distTexto = camino ? `${camino.distancia_m} m (~${camino.duracion_min} min a pie)` : "en parada";
    const infoCercana = cercana ? `<br>Parada cercana: <strong>${cercana.nombre}</strong> (${distTexto})` : "";

    const estado = document.getElementById("estado-gps");
    if (estado) {
        estado.innerHTML = `<strong>Origen:</strong> ${etiqueta || "Punto en mapa"}${infoCercana}`;
    }

    marcadorUsuario
        .bindPopup(`<strong>Origen:</strong> ${etiqueta || "Ubicación seleccionada"}${infoCercana}`)
        .openPopup();
}

function fijarUbicacionDestino(lat, lng, etiqueta = null) {
    destinoCoords = [lat, lng];
    const cercana = paradaLegalMasCercana(lat, lng);
    const estado = document.getElementById("estado-gps");
    if (estado) {
        estado.innerHTML = `<strong>Destino:</strong> ${etiqueta || "Punto en mapa"}${cercana ? ` (Parada cercana: ${cercana.nombre})` : ""}`;
    }

    if (marcadorDestino) map.removeLayer(marcadorDestino);
    marcadorDestino = L.circleMarker([lat, lng], {
        radius: 8, fillColor: "#f43f5e", color: "#0f172a", weight: 2, fillOpacity: 1
    }).bindPopup(`<strong>Destino:</strong> ${etiqueta || "Ubicación seleccionada"}`).addTo(map).openPopup();
}

async function calcularRuta() {
    if (!usuarioCoords || !destinoCoords) {
        document.getElementById("resultado").innerHTML =
            `<span class="badge b-alert">FALTA PUNTO</span> Marca un <strong>Origen</strong> y un <strong>Destino</strong> en el mapa o desde las paradas de una ruta.`;
        return;
    }

    const saldoVal = parseFloat(document.getElementById("saldo")?.value ?? "50");
    const metodoVal = document.getElementById("metodo-pago")?.value || "tarjeta";
    const horaVal = document.getElementById("hora-salida")?.value || null;
    const recargaAbordoVal = document.getElementById("recarga-abordo")?.checked ?? false;

    const payload = {
        origen_id: null,
        usuario_coords: usuarioCoords,
        destino_id: null,
        destino_coords: destinoCoords,
        saldo: isNaN(saldoVal) ? 0 : saldoVal,
        metodo_pago: metodoVal,
        hora_salida: horaVal,
        permitir_recarga_abordo: recargaAbordoVal
    };

    const res = await fetch("/api/buscar-ruta", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
    });
    const data = await res.json();
    const box = document.getElementById("resultado");
    limpiarCapas();

    if (!data.exito) {
        tramosRutaActual = [];
        box.innerHTML = `<span class="badge b-alert">AVISO</span> ${data.motivo}`;
        return;
    }

    const tipoViaje = data.transbordos > 0 ? `${data.transbordos} transbordo(s)` : "Ruta directa";
    const etiquetaPago = data.metodo_pago === "efectivo" ? "Efectivo ($15/abordaje)" : "Tarjeta ($13/abordaje)";
    const infoCaminata = data.caminata_total_m > 0
        ? `<br><strong>Caminata total:</strong> ${data.caminata_total_m} m (~${data.caminata_tiempo_min} min)`
        : "";

    const infoRecarga = (data.recargas && data.recargas.length > 0)
        ? `<div class="paso" style="border-left:3px solid #f59e0b; padding-left:8px;">
             <span class="badge b-alert">RECARGA AUTOMÁTICA</span> <strong>${data.recargas.join(", ")}</strong><br>
             <small>Se recargaron $50.00 · Costo viaje: $${data.costo_total.toFixed(2)} · Saldo final: $${data.saldo_final.toFixed(2)}</small>
           </div>`
        : `<br><strong>Tarifa (${etiquetaPago}):</strong> $${data.costo_total.toFixed(2)} · <strong>Restante:</strong> $${data.saldo_final.toFixed(2)}`;

    const todosLosPuntos = [];
    let htmlPasos = "";

    if (data.caminata_detalle && data.caminata_detalle.length > 0) {
        for (const c of data.caminata_detalle) {
            if (c.distancia_m < 10) continue;
            let distMostrar = c.distancia_m;
            let minMostrar = c.tiempo_min;
            if (c.coords_origen && c.coords_destino) {
                const cam = await obtenerCaminoPeatonal(c.coords_origen, c.coords_destino);
                distMostrar = cam.distancia_m;
                minMostrar = cam.duracion_min;
                L.polyline(cam.coords, {
                    color: "#10b981",
                    weight: 5,
                    opacity: 0.9,
                    dashArray: "8, 8",
                    lineCap: "round"
                }).bindPopup(`<strong>Caminata:</strong> ${c.desde} → ${c.hacia} (${distMostrar} m)`)
                  .addTo(capaCaminata);
                cam.coords.forEach(pt => todosLosPuntos.push(pt));
            }
            htmlPasos += `
                <div class="paso">
                    <span class="badge b-walk">A PIE</span> <strong>${distMostrar} m</strong> (~${minMostrar} min)<br>
                    <small>${c.desde} → ${c.hacia}</small>
                </div>
            `;
        }
    }

    const segmentosPorRuta = [];
    let actual = null;
    let tramosDesviados = 0;

    for (const paso of data.pasos) {
        if (paso.accion === "ABORDAJE" || paso.accion === "DESCENSO") {
            htmlPasos += `
                <div class="paso">
                    <span class="badge b-bus">${paso.accion}</span> <strong>${paso.ruta}</strong><br>
                    <small>${paso.desde}</small>
                </div>
            `;
        }

        if (paso.accion === "CAMION") {
            if (paso.incidencia === "DESVIO_VIAL" && paso.desvio_detalle) {
                tramosDesviados += paso.tramos_afectados || 1;
                const dDesv = paso.desvio_detalle;
                const demoraMin = dDesv.demora_min || 3;
                const tipoDesvio = dDesv.tipo || "CALLES_ALTERNAS";

                if (Array.isArray(dDesv.coords_antes) && dDesv.coords_antes.length >= 2) {
                    dibujarPolilineaConContorno(dDesv.coords_antes, paso.color || "#0f766e", 6);
                    dDesv.coords_antes.forEach(c => todosLosPuntos.push(c));
                }

                if (Array.isArray(dDesv.coords_desvio) && dDesv.coords_desvio.length >= 2) {
                    const descMapa = tipoDesvio === "CONTRAFLUJO"
                        ? `<strong>Corredor cerrado (carril a contraflujo):</strong><br>${paso.desde} → ${paso.hacia} (+${demoraMin} min)`
                        : `<strong>Replanificación del Derrotero (${dDesv.algoritmo || "A* Vial"}):</strong><br>La unidad rodea el cierre y se reincorpora a su ruta oficial rumbo a terminal (+${demoraMin} min)`;

                    L.polyline(dDesv.coords_desvio, {
                        color: "#f97316",
                        weight: 6,
                        opacity: 0.95,
                        dashArray: "10, 8",
                        lineCap: "round"
                    }).bindPopup(descMapa).addTo(capaRutas);
                    dDesv.coords_desvio.forEach(c => todosLosPuntos.push(c));
                }

                if (Array.isArray(dDesv.coords_despues) && dDesv.coords_despues.length >= 2) {
                    L.polyline(dDesv.coords_despues, {
                        color: paso.color || "#0f766e",
                        weight: 4,
                        opacity: 0.65,
                        dashArray: "4, 6",
                        lineCap: "round"
                    }).bindPopup(`<strong>Continuación del derrotero oficial:</strong><br>${paso.ruta} reincorporada rumbo a terminal`)
                      .addTo(capaRutas);
                }

                const tituloPasoDesvio = tipoDesvio === "CONTRAFLUJO"
                    ? "TRAMO BLOQUEADO (CONTRAFLUJO)"
                    : "DESVÍO + REINCORPORACIÓN AL DERROTERO (A* VIAL)";
                const detallePasoDesvio = tipoDesvio === "CONTRAFLUJO"
                    ? `Vialidad sin calle paralela: avance lento en <strong>${paso.desde} → ${paso.hacia}</strong> (+${demoraMin} min)`
                    : `Cierre en <strong>${paso.desde} → ${paso.hacia}</strong>: la unidad rodea por calles alternas y se reincorpora a su derrotero oficial hacia la terminal (+${demoraMin} min)`;

                htmlPasos += `
                    <div class="paso" style="border-left:3px solid #f97316; padding-left:8px;">
                        <span class="badge b-alert">${tituloPasoDesvio}</span> <strong>+${demoraMin} min</strong><br>
                        <small>${detallePasoDesvio}</small>
                    </div>
                `;
                actual = null;
                continue;
            }

            const ptsTramo = extraerCoordsTramo(paso.polilinea, paso.coords_origen, paso.coords_destino);
            if (!actual || actual.ruta !== paso.ruta) {
                actual = {
                    ruta: paso.ruta,
                    color: paso.color || "#38bdf8",
                    coords: [...ptsTramo]
                };
                segmentosPorRuta.push(actual);
            } else {
                actual.coords.push(...ptsTramo.slice(1));
            }
        }
    }

    const demoraExtra = data.demora_bloqueo_min || 0;
    const notaDemora = demoraExtra > 0
        ? ` <span style="color:#fb923c;">(+${demoraExtra} min por bloqueo)</span>`
        : "";

    let html = "";
    if (tramosDesviados > 0) {
        html += `
            <div class="paso" style="border-left:3px solid #f97316; padding-left:8px;">
                <span class="badge b-alert">REPLANIFICACIÓN ACTIVA</span> <strong>${tramosDesviados} tramo(s) afectado(s)</strong><br>
                <small>Trayectoria ajustada en naranja con reincorporación obligatoria al derrotero oficial.</small>
            </div>
        `;
    }

    html += `
        <strong>Tiempo estimado:</strong> ${data.tiempo_total_min} min${notaDemora} (${tipoViaje})
        ${infoCaminata}
        ${infoRecarga}<br>
        <strong>Unidades a abordar:</strong> ${data.rutas_usadas.join(" → ")}
        <hr style="border-color:#334155">
        ${htmlPasos}
    `;

    segmentosPorRuta.forEach(seg => {
        dibujarPolilineaConContorno(seg.coords, seg.color, 6);
        seg.coords.forEach(c => todosLosPuntos.push(c));

        L.circleMarker(seg.coords[0], {
            radius: 7, fillColor: "#38bdf8", color: "#fff", weight: 2, fillOpacity: 1
        }).bindPopup(`<strong>Abordar:</strong> ${seg.ruta}`).addTo(capaRutas);

        L.circleMarker(seg.coords[seg.coords.length - 1], {
            radius: 7, fillColor: "#f43f5e", color: "#fff", weight: 2, fillOpacity: 1
        }).bindPopup(`<strong>Bajar:</strong> ${seg.ruta}`).addTo(capaRutas);
    });

    box.innerHTML = html;
    if (todosLosPuntos.length > 0) {
        map.fitBounds(todosLosPuntos, { padding: [45, 45] });
    }
}

function toggleModoBloqueoMapa() {
    modoBloqueoMapa = !modoBloqueoMapa;
    const btn = document.getElementById("btn-modo-bloqueo");
    if (btn) {
        btn.textContent = modoBloqueoMapa ? "Clic en el mapa (Activo)..." : "Poner bloqueo en mapa";
        btn.style.outline = modoBloqueoMapa ? "2px solid #ef4444" : "none";
    }
    const estado = document.getElementById("estado-gps");
    if (estado && modoBloqueoMapa) {
        estado.innerHTML = `<span style="color:#fb923c;"><strong>Modo bloqueo activo:</strong> Haz clic sobre cualquier calle de la ruta para cerrarla.</span>`;
    }
}

async function agregarBloqueoEnMapa(lat, lng) {
    bloqueosCoords.push([lat, lng]);

    L.circleMarker([lat, lng], {
        radius: 9,
        fillColor: "#ef4444",
        color: "#ffffff",
        weight: 2,
        fillOpacity: 1
    }).bindPopup(`<strong>Bloqueo Vial #${bloqueosCoords.length}</strong><br>Zona cerrada (radio ~90 m)`).addTo(capaBloqueos);

    L.circle([lat, lng], {
        radius: 90,
        color: "#ef4444",
        fillColor: "#ef4444",
        fillOpacity: 0.18,
        weight: 1
    }).addTo(capaBloqueos);

    if (modoBloqueoMapa) toggleModoBloqueoMapa();

    const box = document.getElementById("estado-fallos");
    if (box) {
        box.classList.remove("oculto");
        box.innerHTML = `<span class="badge b-alert">BLOQUEOS EN MAPA (${bloqueosCoords.length})</span> Recalculando desvío por calles alternas...`;
    }

    await fetch("/api/incidentes-punto", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lat, lng })
    });

    if (usuarioCoords && destinoCoords) {
        await calcularRuta();
    }
}

async function restaurarRed() {
    await fetch("/api/restaurar", { method: "POST" });
    bloqueosCoords = [];
    if (capaBloqueos) capaBloqueos.clearLayers();
    if (modoBloqueoMapa) toggleModoBloqueoMapa();
    const box = document.getElementById("estado-fallos");
    if (box) box.classList.add("oculto");
    if (usuarioCoords && destinoCoords) {
        await calcularRuta();
    }
}

async function irAPuntoRecargaCercano() {
    if (!usuarioCoords) {
        document.getElementById("resultado").innerHTML =
            `<span class="badge b-alert">FALTA ORIGEN</span> Marca tu ubicación en el mapa o usa tu GPS primero.`;
        return;
    }

    const res = await fetch("/api/ir-a-recargar", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ usuario_coords: usuarioCoords })
    });
    const data = await res.json();
    const box = document.getElementById("resultado");
    limpiarCapas();

    if (!data.exito) {
        box.innerHTML = `<span class="badge b-alert">AVISO</span> ${data.motivo}`;
        return;
    }

    const tramo = data.caminata_detalle[0];
    const cam = await obtenerCaminoPeatonal(tramo.coords_origen, tramo.coords_destino);

    L.polyline(cam.coords, {
        color: "#f59e0b",
        weight: 5,
        opacity: 0.95,
        dashArray: "8, 8",
        lineCap: "round"
    }).bindPopup(`<strong>Camino a punto de recarga:</strong><br>${data.recargas[0]} (${cam.distancia_m} m)`).addTo(capaCaminata);

    L.circleMarker(tramo.coords_destino, {
        radius: 9,
        fillColor: "#f59e0b",
        color: "#ffffff",
        weight: 2,
        fillOpacity: 1
    }).bindPopup(`<strong>Punto de Recarga Ulúa:</strong><br>${data.recargas[0]}`).addTo(capaCaminata).openPopup();

    box.innerHTML = `
        <div class="paso" style="border-left:3px solid #f59e0b; padding-left:8px;">
            <span class="badge b-alert">RECARGA DE TARJETA ULÚA</span><br>
            <strong>Destino:</strong> ${data.recargas[0]}<br>
            <small>Caminata estimada: <strong>${cam.distancia_m} m</strong> (~${cam.duracion_min} min a pie)</small>
        </div>
    `;

    map.fitBounds(cam.coords, { padding: [50, 50] });
}