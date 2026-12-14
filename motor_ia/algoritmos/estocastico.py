import json
import random
from motor_ia.grafo.red_multimodal import distancia_haversine_km


def restaurar_red_normal(grafo):
    for _, _, data in grafo.edges(data=True):
        data["tiempo_actual"] = data["tiempo_base"] * (1.5 if data["tipo"] == "TRANSBORDO" else 1.0)
        data["incidencia"] = None


def _polilinea_arista(grafo, u, v, data) -> list:
    poli = data.get("polilinea")
    if isinstance(poli, str) and poli.strip().startswith("["):
        try:
            poli = json.loads(poli)
        except Exception:
            poli = None
    if isinstance(poli, list) and len(poli) >= 2:
        return poli
    return [
        [grafo.nodes[u]["lat"], grafo.nodes[u]["lng"]],
        [grafo.nodes[v]["lat"], grafo.nodes[v]["lng"]],
    ]


def _distancia_punto_segmento_m(lat: float, lng: float, p1: list, p2: list) -> float:
    """Distancia mínima en metros desde (lat, lng) hasta el segmento de recta [p1, p2]."""
    x, y = lng, lat
    x1, y1 = p1[1], p1[0]
    x2, y2 = p2[1], p2[0]
    dx, dy = x2 - x1, y2 - y1
    if dx == 0 and dy == 0:
        return distancia_haversine_km(lat, lng, y1, x1) * 1000.0
    t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
    proy_lng = x1 + t * dx
    proy_lat = y1 + t * dy
    return distancia_haversine_km(lat, lng, proy_lat, proy_lng) * 1000.0


def inyectar_fallos_estocasticos(grafo, eventos_bd: list, prob_trafico: float = 0.35, prob_bloqueo: float = 0.12) -> list:
    restaurar_red_normal(grafo)
    eventos_por_tramo = {e["id_tramo"]: e for e in eventos_bd if e["id_tramo"]}
    incidencias = []

    for _, _, data in grafo.edges(data=True):
        if data["tipo"] != "CAMION":
            continue

        id_tramo = data.get("id_tramo")
        if id_tramo in eventos_por_tramo:
            ev = eventos_por_tramo[id_tramo]
            if random.random() < ev["probabilidad"]:
                data["tiempo_actual"] = data["tiempo_base"] * ev["multiplicador_tiempo"]
                data["incidencia"] = ev["tipo_evento"]
                incidencias.append(f"{data['nombre_ruta']}: {ev['tipo_evento']}")
                continue

        tiro = random.random()
        if tiro < prob_bloqueo:
            data["tiempo_actual"] = float("inf")
            data["incidencia"] = "BLOQUEO_TOTAL"
            incidencias.append(f"{data['nombre_ruta']}: BLOQUEO_TOTAL")
        elif tiro < (prob_bloqueo + prob_trafico):
            factor = random.uniform(1.3, 2.0)
            data["tiempo_actual"] = data["tiempo_base"] * factor
            data["incidencia"] = f"TRAFICO_x{factor:.1f}"

    return incidencias


def bloquear_tramos(grafo, ids_tramo) -> list:
    """Marca los tramos afectados como DESVIO_VIAL y propaga el cierre a cualquier
    ruta Ulúa cuya polilínea cruce el corredor cerrado (<= 35 m)."""
    puntos_cerrados = []

    for u, v, data in grafo.edges(data=True):
        if data["tipo"] == "CAMION" and data.get("id_tramo") in ids_tramo:
            poli = _polilinea_arista(grafo, u, v, data)
            puntos_cerrados.extend(poli[::2] + [poli[-1]])

    hechos = []
    for u, v, data in grafo.edges(data=True):
        if data["tipo"] != "CAMION":
            continue

        es_seleccionado = data.get("id_tramo") in ids_tramo
        pts_arista = _polilinea_arista(grafo, u, v, data)
        muestra = pts_arista[::2] + [pts_arista[-1]]

        misma_calle = any(
            distancia_haversine_km(p[0], p[1], z[0], z[1]) * 1000.0 <= 35.0
            for p in muestra
            for z in puntos_cerrados
        )

        if es_seleccionado or misma_calle:
            data["tiempo_actual"] = data["tiempo_base"] + 1.5
            data["incidencia"] = "DESVIO_VIAL"
            hechos.append(data["id_tramo"])

    return hechos


def bloquear_por_coordenada(grafo, lat: float, lng: float, radio_m: float = 65.0) -> list:
    """Detecta espacialmente las aristas de transporte cuya polilínea (cualquier segmento)
    pasa a <= radio_m del incidente (lat, lng) y activa su replanificación."""
    ids_afectados = []
    for u, v, data in grafo.edges(data=True):
        if data["tipo"] != "CAMION":
            continue
        poli = _polilinea_arista(grafo, u, v, data)
        if any(_distancia_punto_segmento_m(lat, lng, poli[i], poli[i + 1]) <= radio_m for i in range(len(poli) - 1)):
            ids_afectados.append(data["id_tramo"])

    return bloquear_tramos(grafo, ids_afectados) if ids_afectados else []