"""Búsqueda Informada A* sobre el Grafo Vial Urbano (OpenStreetMap / Overpass)
con respaldo heurístico espacial y recuperación hacia adelante del derrotero."""
import heapq
from itertools import count
import json
import math
import ssl
import urllib.parse
import urllib.request
from motor_ia.grafo.red_multimodal import distancia_haversine_km


VELOCIDADES_VIA_KMH = {
    "primary": 38.0,
    "primary_link": 30.0,
    "secondary": 32.0,
    "secondary_link": 26.0,
    "tertiary": 26.0,
    "tertiary_link": 22.0,
    "residential": 20.0,
    "unclassified": 20.0,
    "living_street": 15.0,
}


#Agente de búsqueda de rutas en la red Ulúa usando A* con heurística basada en distancia y velocidad maxima de la red
""""Actúa cuando el entorno sufre bloqueos viales; calcula una ruta de desvío por calles reales de OpenStreetMap
y se reincorpora obligatoriamente al derrotero oficial rumbo a la terminal."""

class ReplanificadorDesvioAStarVial:
    def __init__(self, radio_bloqueo_m: float = 28.0):
        self.radio_bloqueo_m = radio_bloqueo_m
        self.ctx_ssl = ssl._create_unverified_context()
        self._cache_zonas = {}

    def _descargar_grafo_calles(self, origen: tuple, destino: tuple) -> tuple[dict, dict]:
        margen = 0.0060
        south = round(min(origen[0], destino[0]) - margen, 3)
        north = round(max(origen[0], destino[0]) + margen, 3)
        west = round(min(origen[1], destino[1]) - margen, 3)
        east = round(max(origen[1], destino[1]) + margen, 3)
        clave = (south, west, north, east)

        if clave in self._cache_zonas:
            return self._cache_zonas[clave]

        query = f"""
        [out:json][timeout:4];
        (
          way["highway"~"^(primary|primary_link|secondary|secondary_link|tertiary|tertiary_link|residential|unclassified)$"]({south},{west},{north},{east});
        );
        (._;>;);
        out body;
        """
        nodos = {}
        adyacencia = {}

        for endpoint in (
            "https://overpass-api.de/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter",
        ):
            try:
                data_post = urllib.parse.urlencode({"data": query}).encode("utf-8")
                req = urllib.request.Request(
                    endpoint,
                    data=data_post,
                    headers={"User-Agent": "UluaVeracruz-IA/1.0"},
                )
                with urllib.request.urlopen(req, timeout=3.5, context=self.ctx_ssl) as resp:
                    osm = json.loads(resp.read().decode())

                for el in osm.get("elements", []):
                    if el.get("type") == "node":
                        nodos[el["id"]] = (el["lat"], el["lon"])

                for el in osm.get("elements", []):
                    if el.get("type") != "way":
                        continue
                    tags = el.get("tags", {})
                    hw = tags.get("highway", "residential")
                    vel_kmh = VELOCIDADES_VIA_KMH.get(hw, 20.0)
                    oneway = str(tags.get("oneway", "no")).lower()
                    nombre_calle = tags.get("name", hw)
                    nds = el.get("nodes", [])

                    for i in range(len(nds) - 1):
                        u, v = nds[i], nds[i + 1]
                        if u not in nodos or v not in nodos:
                            continue
                        lat1, lng1 = nodos[u]
                        lat2, lng2 = nodos[v]
                        d_km = distancia_haversine_km(lat1, lng1, lat2, lng2)
                        t_min = (d_km / vel_kmh) * 60.0

                        if oneway == "-1":
                            adyacencia.setdefault(v, []).append((u, t_min, d_km * 1000.0, nombre_calle))
                        elif oneway in ("yes", "true", "1"):
                            adyacencia.setdefault(u, []).append((v, t_min, d_km * 1000.0, nombre_calle))
                        else:
                            adyacencia.setdefault(u, []).append((v, t_min, d_km * 1000.0, nombre_calle))
                            adyacencia.setdefault(v, []).append((u, t_min, d_km * 1000.0, nombre_calle))

                if nodos and adyacencia:
                    self._cache_zonas[clave] = (nodos, adyacencia)
                    return nodos, adyacencia
            except Exception:
                continue

        return {}, {}

    def _nodos_cercanos(self, nodos: dict, adyacencia: dict, punto: tuple, limite: int = 4) -> list:
        candidatos = []
        for nid, coords in nodos.items():
            if nid not in adyacencia:
                continue
            d_m = distancia_haversine_km(punto[0], punto[1], coords[0], coords[1]) * 1000.0
            if d_m <= 150.0:
                candidatos.append((d_m, nid))
        candidatos.sort()
        return [nid for _, nid in candidatos[:limite]]

    def _segmento_bloqueado(self, p1: tuple, p2: tuple, zona_interior: list) -> bool:
        mid = ((p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0)
        for pt in (p1, mid, p2):
            for pb in zona_interior:
                if distancia_haversine_km(pt[0], pt[1], pb[0], pb[1]) * 1000.0 < self.radio_bloqueo_m:
                    return True
        return False

    def _respaldo_osrm_local(self, origen: tuple, destino: tuple, zona_interior: list, dist_base_m: float) -> dict | None:
        mid = ((origen[0] + destino[0]) / 2.0, (origen[1] + destino[1]) / 2.0)
        dlat, dlng = destino[0] - origen[0], destino[1] - origen[1]
        norm = math.hypot(dlat, dlng) or 1.0
        px, py = -dlng / norm, dlat / norm

        mejor = None
        for signo in (1.0, -1.0):
            for radio in (0.0022, 0.0042):
                wp = (mid[0] + signo * px * radio, mid[1] + signo * py * radio)
                url = (
                    f"https://router.project-osrm.org/route/v1/driving/"
                    f"{origen[1]},{origen[0]};{wp[1]},{wp[0]};{destino[1]},{destino[0]}"
                    f"?overview=full&geometries=geojson"
                )
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=2.5, context=self.ctx_ssl) as resp:
                        data = json.loads(resp.read().decode())
                        if not data.get("routes"):
                            continue
                        ruta = data["routes"][0]
                        coords = [[c[1], c[0]] for c in ruta["geometry"]["coordinates"]]
                        dist_m = float(ruta["distance"])
                        if dist_m > max(dist_base_m * 2.8, dist_base_m + 1800.0):
                            continue
                        centro = [
                            c for c in coords
                            if distancia_haversine_km(c[0], c[1], origen[0], origen[1]) * 1000.0 > 75.0
                            and distancia_haversine_km(c[0], c[1], destino[0], destino[1]) * 1000.0 > 75.0
                        ]
                        if not centro:
                            continue
                        cruza = any(
                            distancia_haversine_km(c[0], c[1], pb[0], pb[1]) * 1000.0 < 35.0
                            for c in centro for pb in zona_interior
                        )
                        if not cruza and (mejor is None or dist_m < mejor["dist_m"]):
                            mejor = {"coords": coords, "dist_m": dist_m}
                except Exception:
                    continue
        return mejor

    def buscar_desvio_optimo(self, origen: tuple, destino: tuple, puntos_bloqueados: list) -> dict:
        dist_base_m = max(distancia_haversine_km(origen[0], origen[1], destino[0], destino[1]) * 1000.0, 60.0)
        mid = ((origen[0] + destino[0]) / 2.0, (origen[1] + destino[1]) / 2.0)

        zona_interior = [
            p for p in (puntos_bloqueados or [])
            if distancia_haversine_km(p[0], p[1], origen[0], origen[1]) * 1000.0 > 45.0
            and distancia_haversine_km(p[0], p[1], destino[0], destino[1]) * 1000.0 > 45.0
        ]
        if not zona_interior:
            zona_interior = [mid]

        nodos, adyacencia = self._descargar_grafo_calles(origen, destino)
        if nodos and adyacencia:
            inicios = self._nodos_cercanos(nodos, adyacencia, origen, limite=4)
            metas = set(self._nodos_cercanos(nodos, adyacencia, destino, limite=4))

            if inicios and metas:
                orden = count()
                abiertos = []
                mejor_g = {}

                for nid_ini in inicios:
                    lat_i, lng_i = nodos[nid_ini]
                    h0 = (distancia_haversine_km(lat_i, lng_i, destino[0], destino[1]) / 35.0) * 60.0
                    heapq.heappush(abiertos, (h0, next(orden), 0.0, 0.0, nid_ini, None, [nid_ini]))

                while abiertos:
                    _, _, g_costo, dist_acum_m, actual, calle_prev, camino = heapq.heappop(abiertos)

                    if actual in metas and len(camino) >= 3:
                        coords_ruta = [[origen[0], origen[1]]]
                        for nid in camino:
                            coords_ruta.append([nodos[nid][0], nodos[nid][1]])
                        coords_ruta.append([destino[0], destino[1]])

                        demora_min = max(3, round(((dist_acum_m - dist_base_m) / 1000.0 / 18.0) * 60) + 2)
                        return {
                            "tipo": "CALLES_ALTERNAS",
                            "algoritmo": "AStarVialUrbano",
                            "coords": coords_ruta,
                            "demora_min": demora_min,
                        }

                    if mejor_g.get(actual, float("inf")) <= g_costo:
                        continue
                    mejor_g[actual] = g_costo

                    p_u = nodos[actual]
                    for vecino, t_min, d_seg_m, calle_act in adyacencia.get(actual, []):
                        p_v = nodos[vecino]
                        if self._segmento_bloqueado(p_u, p_v, zona_interior):
                            continue
                        penalizacion_giro = 0.15 if (calle_prev and calle_act != calle_prev) else 0.0
                        nuevo_g = g_costo + t_min + penalizacion_giro

                        if nuevo_g < mejor_g.get(vecino, float("inf")):
                            h_n = (distancia_haversine_km(p_v[0], p_v[1], destino[0], destino[1]) / 35.0) * 60.0
                            heapq.heappush(
                                abiertos,
                                (
                                    nuevo_g + h_n,
                                    next(orden),
                                    nuevo_g,
                                    dist_acum_m + d_seg_m,
                                    vecino,
                                    calle_act,
                                    camino + [vecino],
                                ),
                            )

        respaldo = self._respaldo_osrm_local(origen, destino, zona_interior, dist_base_m)
        if respaldo:
            demora_min = max(3, round(((respaldo["dist_m"] - dist_base_m) / 1000.0 / 18.0) * 60) + 2)
            return {
                "tipo": "CALLES_ALTERNAS",
                "algoritmo": "AStarVialUrbano+RespaldoLocal",
                "coords": respaldo["coords"],
                "demora_min": demora_min,
            }

        demora_cf = max(5, round((dist_base_m / 1000.0 / 8.0) * 60))
        return {
            "tipo": "CONTRAFLUJO",
            "algoritmo": "AStarVialUrbano",
            "coords": None,
            "demora_min": demora_cf,
        }

    def replanificar_derrotero_autobus(
        self,
        coords_derrotero_completo: list,
        puntos_bloqueados: list,
        radio_corte_m: float = 420.0,
    ) -> dict:
        """Replanificación dinámica del derrotero del autobús (Agente Vehículo):
        rodea la zona bloqueada por calles alternas y se reincorpora más adelante
        sobre su derrotero en el sentido activo de marcha, sin retroceder al cierre."""
        if not coords_derrotero_completo or len(coords_derrotero_completo) < 2:
            return {"tipo": "SIN_CAMBIOS", "coords_desvio": [], "demora_min": 0}

        if not puntos_bloqueados:
            return {
                "tipo": "NORMAL",
                "coords_antes": coords_derrotero_completo,
                "coords_desvio": [],
                "coords_despues": [],
                "demora_min": 0,
            }

        idx_min = 0
        dist_min = float("inf")
        pb_ref = puntos_bloqueados[0]
        for idx, pt in enumerate(coords_derrotero_completo):
            for pb in puntos_bloqueados:
                d_m = distancia_haversine_km(pt[0], pt[1], pb[0], pb[1]) * 1000.0
                if d_m < dist_min:
                    dist_min = d_m
                    idx_min = idx
                    pb_ref = pb

        idx_salida = idx_min
        acum_atras = 0.0
        while idx_salida > 0:
            acum_atras += (
                distancia_haversine_km(
                    coords_derrotero_completo[idx_salida][0],
                    coords_derrotero_completo[idx_salida][1],
                    coords_derrotero_completo[idx_salida - 1][0],
                    coords_derrotero_completo[idx_salida - 1][1],
                )
                * 1000.0
            )
            idx_salida -= 1
            dist_lineal_pb = (
                distancia_haversine_km(
                    coords_derrotero_completo[idx_salida][0],
                    coords_derrotero_completo[idx_salida][1],
                    pb_ref[0],
                    pb_ref[1],
                )
                * 1000.0
            )
            if acum_atras >= radio_corte_m and dist_lineal_pb >= 150.0:
                break

        idx_entrada = idx_min
        acum_adelante = 0.0
        while idx_entrada < len(coords_derrotero_completo) - 1:
            acum_adelante += (
                distancia_haversine_km(
                    coords_derrotero_completo[idx_entrada][0],
                    coords_derrotero_completo[idx_entrada][1],
                    coords_derrotero_completo[idx_entrada + 1][0],
                    coords_derrotero_completo[idx_entrada + 1][1],
                )
                * 1000.0
            )
            idx_entrada += 1
            dist_lineal_pb = (
                distancia_haversine_km(
                    coords_derrotero_completo[idx_entrada][0],
                    coords_derrotero_completo[idx_entrada][1],
                    pb_ref[0],
                    pb_ref[1],
                )
                * 1000.0
            )
            if acum_adelante >= radio_corte_m and dist_lineal_pb >= 220.0:
                break

        origen_desvio = tuple(coords_derrotero_completo[idx_salida])
        destino_reincorporacion = tuple(coords_derrotero_completo[idx_entrada])

        dist_final_bloqueo = (
            distancia_haversine_km(
                destino_reincorporacion[0],
                destino_reincorporacion[1],
                pb_ref[0],
                pb_ref[1],
            )
            * 1000.0
        )
        if dist_final_bloqueo < 220.0 and idx_salida < len(coords_derrotero_completo) - 1:
            p_prev = coords_derrotero_completo[max(0, idx_entrada - 2)]
            p_fin = coords_derrotero_completo[idx_entrada]
            dlat = p_fin[0] - p_prev[0]
            dlng = p_fin[1] - p_prev[1]
            norm = math.hypot(dlat, dlng) or 1.0
            destino_reincorporacion = (
                p_fin[0] + (dlat / norm) * 0.0026,
                p_fin[1] + (dlng / norm) * 0.0026,
            )

        resultado = self.buscar_desvio_optimo(
            origen=origen_desvio,
            destino=destino_reincorporacion,
            puntos_bloqueados=[tuple(pb_ref)],
        )

        return {
            "tipo": resultado["tipo"],
            "algoritmo": "AStarVialUrbano+ForwardCorridorRecovery",
            "coords_antes": coords_derrotero_completo[: idx_salida + 1],
            "coords_desvio": resultado["coords"] or coords_derrotero_completo[idx_salida : idx_entrada + 1],
            "coords_despues": coords_derrotero_completo[idx_entrada:],
            "demora_min": resultado["demora_min"],
            "punto_reincorporacion": list(destino_reincorporacion),
        }


# Alias de compatibilidad
ReplanificadorDesvioHillClimbing = ReplanificadorDesvioAStarVial