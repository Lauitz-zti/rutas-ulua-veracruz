from datetime import time, datetime
import heapq
import json
from itertools import count
from pathlib import Path
from motor_ia.grafo.red_multimodal import RedMultimodalUlua, distancia_haversine_km
from motor_ia.algoritmos.restricciones import (
    puede_abordar,
    costo_abordaje,
    MONTO_RECARGA,
    VELOCIDAD_PEATON_KMH,
)
from motor_ia.algoritmos.busqueda_local_desvios import ReplanificadorDesvioAStarVial


def _cargar_recargas_por_defecto() -> list:
    ruta_json = Path(__file__).parents[2] / "datos" / "carga" / "puntos_recarga.json"
    if ruta_json.exists():
        return json.loads(ruta_json.read_text(encoding="utf-8"))
    return []


RECARGAS = _cargar_recargas_por_defecto()


#Agente de búsqueda de rutas en la red Ulúa usando A* con heurística basada en distancia y velocidad maxima de la red
""""Decide cómo ir de un punto A a un punto B (o a recargar su tarjeta)
minimizando el tiempo total de viaje, caminata y transbordos, respetando su saldo/efectivo y los horarios de servicio."""

class BuscadorRutasAStar:
    def __init__(self, red: RedMultimodalUlua, puntos_recarga: list = None):
        self.red = red #recibe el grafo
        self.puntos_recarga = puntos_recarga if puntos_recarga is not None else RECARGAS #marca los puntos de recarga oficiales de la red Ulúa (si no se pasan como argumento)
        self.replanificador = ReplanificadorDesvioAStarVial() #para bloqueos

        self.v_max = max( #admite una heuristica admisible para A* basada en la velocidad máxima de la red (km/h)
            #recorre todos los aristas de tipo "CAMION" y calcula la velocidad máxima de la red en km/h
            distancia_haversine_km(
                red.grafo.nodes[u]["lat"],
                red.grafo.nodes[u]["lng"],
                red.grafo.nodes[v]["lat"],
                red.grafo.nodes[v]["lng"],
            ) #comapara la distancia entre las paradas y el tiempo base de la ruta para calcular la velocidad en km/h
            / d["tiempo_base"]
            * 60.0 #divide entre el tiempo base en minutos para obtener la velocidad en km/h
            for u, v, d in red.grafo.edges(data=True)
            if d["tipo"] == "CAMION"
        )

    #verifica el tiempo estimado de viaje entre dos nodos
    def _heuristica(self, grafo, nodo_actual, nodo_destino) -> float:
        n1 = grafo.nodes[nodo_actual]
        n2 = grafo.nodes[nodo_destino]
        dist_km = distancia_haversine_km(n1["lat"], n1["lng"], n2["lat"], n2["lng"])
        return (dist_km / self.v_max) * 60.0

#Busca las paradas oficiales mas cercanas al origen y destino del usuario 
# y construye un grafo temporal para buscar la ruta más rápida entre ellos
    def _conectar_punto_libre(self, grafo_temp, nodo_virtual, lat, lng, es_origen=True, k=12):
        grafo_temp.add_node(
            nodo_virtual,
            lat=lat,
            lng=lng,
            nombre="Tu ubicación" if es_origen else "Destino seleccionado",
        )
        distancias = []
        for pid, p in self.red.paradas.items():
            d_km = distancia_haversine_km(lat, lng, p["lat"], p["lng"])
            if d_km <= 2.5:
                distancias.append((d_km, pid))
        distancias.sort()

        for d_km, pid in distancias[: (k or len(distancias))]:
            tiempo_cam = (d_km / VELOCIDAD_PEATON_KMH) * 60.0
            u, v = (nodo_virtual, (pid, "PIE")) if es_origen else ((pid, "PIE"), nodo_virtual)
            grafo_temp.add_edge(
                u,
                v,
                tipo="CAMINATA",
                tiempo_base=tiempo_cam,
                tiempo_actual=tiempo_cam * 1.4,
                tiempo_real_min=tiempo_cam,
                costo=0.0,
                distancia_km=d_km,
            )

#Crea una copia del grafo y busca la ruta mas rapida entre origen y destino 
    def buscar(
        self,
        destino_id: int = None,
        origen_id: int = None,
        usuario_coords: tuple = None,
        destino_coords: tuple = None,
        hora_salida: time = None,
        saldo: float = 50.0,
        metodo_pago: str = "tarjeta",
        permitir_recarga_abordo: bool = True,
        puntos_bloqueados: list = None,
    ) -> dict:
        grafo_temp = self.red.grafo.copy()

        if usuario_coords is not None:
            inicio = ("USUARIO_ACTUAL", "PIE")
            self._conectar_punto_libre(
                grafo_temp, inicio, usuario_coords[0], usuario_coords[1], es_origen=True
            )
        elif origen_id is not None:
            inicio = (origen_id, "PIE")
        else:
            return {"exito": False, "motivo": "Indica tu ubicación en el mapa o una parada de origen."}

        if destino_coords is not None:
            meta = ("DESTINO_ACTUAL", "PIE")
            self._conectar_punto_libre(
                grafo_temp, meta, destino_coords[0], destino_coords[1], es_origen=False
            )
        elif destino_id is not None:
            meta = (destino_id, "PIE")
        else:
            return {"exito": False, "motivo": "Indica un destino en el mapa o selecciona una parada."}

        hora_salida = hora_salida or datetime.now().time()
        if metodo_pago == "tarjeta":
            self._conectar_recargas(grafo_temp, inicio)

        camino, minutos, saldo_final, tipo_recarga = self._a_estrella(
            grafo_temp, inicio, meta, saldo, hora_salida, metodo_pago, permitir_recarga_abordo
        )
        if camino is None:
            return {"exito": False, "motivo": "Sin ruta posible: revisa saldo/efectivo, horario (5:30 a 23:00) o bloqueos."}

        pasos, caminata, demora_bloqueo_min = self._formatear_itinerario(
            grafo_temp, camino, puntos_bloqueados or []
        )
        rutas_usadas = [p["ruta"] for p in pasos if p["accion"] == "ABORDAJE"]
        recargas = [grafo_temp.nodes[n]["nombre"] for n in camino if n[0] == "RECARGA"]
        if tipo_recarga == "ABORDO":
            recargas.append("A bordo de la unidad (al abordar)")

        tarifa_unit = costo_abordaje(metodo_pago)
        return {
            "exito": True,
            "tiempo_total_min": round(minutos + demora_bloqueo_min, 1),
            "demora_bloqueo_min": demora_bloqueo_min,
            "transbordos": max(0, len(rutas_usadas) - 1),
            "rutas_usadas": rutas_usadas,
            "recargas": recargas,
            "tipo_recarga": tipo_recarga,
            "metodo_pago": metodo_pago,
            "costo_total": round(len(rutas_usadas) * tarifa_unit, 2),
            "saldo_final": saldo_final,
            "caminata_total_m": caminata["distancia_total_m"],
            "caminata_tiempo_min": caminata["tiempo_total_min"],
            "caminata_detalle": caminata["tramos"],
            "pasos": pasos,
        }

    def _conectar_recargas(self, g, inicio):
        if not self.puntos_recarga:
            return

        n_ini = g.nodes[inicio]
        recargas_desde_inicio = sorted(
            (distancia_haversine_km(n_ini["lat"], n_ini["lng"], r["lat"], r["lng"]), i)
            for i, r in enumerate(self.puntos_recarga)
        )[:3]

        for i, r in enumerate(self.puntos_recarga):
            nodo = ("RECARGA", i)
            g.add_node(nodo, lat=r["lat"], lng=r["lng"], nombre=f"Recarga: {r['nombre']}")

            cercanas = sorted(
                (distancia_haversine_km(r["lat"], r["lng"], p["lat"], p["lng"]), pid)
                for pid, p in self.red.paradas.items()
            )[:12]
            for d, pid in cercanas:
                if d > 1.5:
                    continue
                otro = (pid, "PIE")
                t = (d / VELOCIDAD_PEATON_KMH) * 60.0
                for u, v in ((nodo, otro), (otro, nodo)):
                    g.add_edge(u, v, tipo="CAMINATA", tiempo_actual=t * 1.4, tiempo_real_min=t, distancia_km=d)

        for d0, idx_r in recargas_desde_inicio:
            nodo_r = ("RECARGA", idx_r)
            t0 = (d0 / VELOCIDAD_PEATON_KMH) * 60.0
            for u, v in ((inicio, nodo_r), (nodo_r, inicio)):
                g.add_edge(u, v, tipo="CAMINATA", tiempo_actual=t0 * 1.4, tiempo_real_min=t0, distancia_km=d0)

    def _a_estrella(self, g, inicio, meta, saldo, hora, metodo_pago="tarjeta", permitir_recarga_abordo=True):
        orden = count()
        abiertos = [(0.0, next(orden), 0.0, 0.0, (inicio, saldo, False, None, 0), [inicio])]
        mejor = {}
        tarifa = costo_abordaje(metodo_pago)
        PENALIZACION_TRANSBORDO = 22.0

        while abiertos:
            _, _, costo, minutos, estado, camino = heapq.heappop(abiertos)
            nodo, dinero, recargo, modo_rec, abordajes = estado
            if nodo == meta:
                return camino, minutos, dinero, modo_rec
            if mejor.get(estado, float("inf")) <= costo:
                continue
            mejor[estado] = costo

            for v, a in g[nodo].items():
                paso, real = a["tiempo_actual"], a.get("tiempo_real_min", a["tiempo_actual"])
                nuevo, ya, nuevo_modo, nuevos_ab = dinero, recargo, modo_rec, abordajes
                if paso == float("inf"):
                    continue

                if a["tipo"] == "ABORDAJE":
                    ruta = self.red.rutas_info[a["id_ruta"]]
                    if metodo_pago == "tarjeta" and dinero < tarifa and not recargo and permitir_recarga_abordo:
                        if not puede_abordar(ruta, dinero + MONTO_RECARGA, hora, minutos, metodo_pago):
                            continue
                        nuevo = (dinero + MONTO_RECARGA) - tarifa
                        ya = True
                        nuevo_modo = "ABORDO"
                        paso += 0.5
                        real += 0.5
                    else:
                        if not puede_abordar(ruta, dinero, hora, minutos, metodo_pago):
                            continue
                        nuevo -= tarifa

                    if abordajes >= 1:
                        paso += PENALIZACION_TRANSBORDO
                    nuevos_ab = abordajes + 1

                if v[0] == "RECARGA" and not recargo and metodo_pago == "tarjeta":
                    nuevo, ya, nuevo_modo = dinero + MONTO_RECARGA, True, "PUNTO_EXTERNO"
                    paso, real = paso + 3.0, real + 3.0

                heapq.heappush(
                    abiertos,
                    (
                        costo + paso + self._heuristica(g, v, meta),
                        next(orden),
                        costo + paso,
                        minutos + real,
                        (v, nuevo, ya, nuevo_modo, nuevos_ab),
                        camino + [v],
                    ),
                )
        return None, 0.0, saldo, None

    def _formatear_itinerario(self, grafo, camino, puntos_bloqueados: list) -> tuple:
        pasos_transporte = []
        tramos_caminata = []
        dist_cam_km = 0.0
        tiempo_cam_min = 0.0
        demora_bloqueo_min = 0.0

        crudos = []
        for i in range(len(camino) - 1):
            u, v = camino[i], camino[i + 1]
            arista = grafo[u][v]
            nodo_u = grafo.nodes[u]
            nodo_v = grafo.nodes[v]

            nombre_u = nodo_u["nombre"] if "nombre" in nodo_u else self.red.paradas[u[0]]["nombre"]
            nombre_v = nodo_v["nombre"] if "nombre" in nodo_v else self.red.paradas[v[0]]["nombre"]
            coords_u = [nodo_u["lat"], nodo_u["lng"]]
            coords_v = [nodo_v["lat"], nodo_v["lng"]]
            tipo = arista["tipo"]

            if tipo in ("CAMINATA", "TRANSBORDO"):
                d_km = arista.get("distancia_km", 0.0)
                t_min = arista.get("tiempo_real_min", arista.get("tiempo_base", 0.0))
                dist_cam_km += d_km
                tiempo_cam_min += t_min
                tramos_caminata.append(
                    {
                        "desde": nombre_u,
                        "hacia": nombre_v,
                        "distancia_m": round(d_km * 1000),
                        "tiempo_min": round(t_min, 1),
                        "coords_origen": coords_u,
                        "coords_destino": coords_v,
                    }
                )
                continue

            polilinea = arista.get("polilinea") or [coords_u, coords_v]
            crudos.append(
                {
                    "accion": tipo,
                    "id_tramo": arista.get("id_tramo"),
                    "desde_id": u[0],
                    "desde": nombre_u,
                    "hacia": nombre_v,
                    "ruta": arista.get("nombre_ruta", "Ruta Ulúa"),
                    "color": arista.get("color_hex", "#0f766e"),
                    "tiempo_min": round(arista["tiempo_actual"], 1),
                    "incidencia": arista.get("incidencia"),
                    "polilinea": polilinea,
                    "coords_origen": coords_u,
                    "coords_destino": coords_v,
                }
            )

        idx = 0
        while idx < len(crudos):
            paso = crudos[idx]
            if paso["accion"] == "CAMION" and paso["incidencia"] == "DESVIO_VIAL":
                grupo = [paso]
                while (
                    idx + 1 < len(crudos)
                    and crudos[idx + 1]["accion"] == "CAMION"
                    and crudos[idx + 1]["incidencia"] == "DESVIO_VIAL"
                    and crudos[idx + 1]["ruta"] == paso["ruta"]
                ):
                    idx += 1
                    grupo.append(crudos[idx])

                derrotero_grupo = []
                for k, tr in enumerate(grupo):
                    pts = (
                        tr["polilinea"]
                        if isinstance(tr["polilinea"], list)
                        else json.loads(tr["polilinea"] or "[]")
                    )
                    if not pts:
                        pts = [tr["coords_origen"], tr["coords_destino"]]
                    derrotero_grupo = pts[:] if k == 0 else derrotero_grupo + pts[1:]

                if puntos_bloqueados and derrotero_grupo:
                    pin_cercano = min(
                        puntos_bloqueados,
                        key=lambda pb: min(
                            distancia_haversine_km(pb[0], pb[1], pt[0], pt[1]) for pt in derrotero_grupo
                        ),
                    )
                    pines_usar = [pin_cercano]
                else:
                    pines_usar = derrotero_grupo[:1] if derrotero_grupo else []

                try:
                    plan_desvio = self.replanificador.replanificar_derrotero_autobus(
                        coords_derrotero_completo=derrotero_grupo,
                        puntos_bloqueados=pines_usar,
                    )
                except Exception:
                    plan_desvio = {
                        "tipo": "CONTRAFLUJO",
                        "algoritmo": "AStarVialUrbano",
                        "coords_antes": [],
                        "coords_desvio": derrotero_grupo,
                        "coords_despues": [],
                        "demora_min": 4,
                    }

                demora_bloqueo_min += plan_desvio.get("demora_min", 0)

                pasos_transporte.append(
                    {
                        "accion": "CAMION",
                        "id_tramo": grupo[0]["id_tramo"],
                        "desde": grupo[0]["desde"],
                        "hacia": grupo[-1]["hacia"],
                        "ruta": paso["ruta"],
                        "color": paso["color"],
                        "incidencia": "DESVIO_VIAL",
                        "tramos_afectados": len(grupo),
                        "desvio_detalle": plan_desvio,
                    }
                )
            else:
                pasos_transporte.append(paso)
            idx += 1

        resumen_caminata = {
            "distancia_total_m": round(dist_cam_km * 1000),
            "tiempo_total_min": round(tiempo_cam_min, 1),
            "tramos": tramos_caminata,
        }
        return pasos_transporte, resumen_caminata, demora_bloqueo_min

    def buscar_punto_recarga_cercano(self, usuario_coords: tuple) -> dict:
        """Agente Peatón: encuentra el punto de recarga Ulúa más cercano a la ubicación
        del usuario y construye el itinerario peatonal hacia él."""
        if not usuario_coords:
            return {"exito": False, "motivo": "Marca tu ubicación en el mapa o activa tu GPS."}

        if not self.puntos_recarga:
            return {"exito": False, "motivo": "No hay puntos de recarga registrados."}

        lat_u, lng_u = usuario_coords
        mejor_pt = min(
            self.puntos_recarga,
            key=lambda r: distancia_haversine_km(lat_u, lng_u, r["lat"], r["lng"]),
        )
        dist_km = distancia_haversine_km(lat_u, lng_u, mejor_pt["lat"], mejor_pt["lng"])
        tiempo_min = round((dist_km / VELOCIDAD_PEATON_KMH) * 60.0, 1)

        return {
            "exito": True,
            "solo_recarga": True,
            "tiempo_total_min": max(1.0, tiempo_min),
            "demora_bloqueo_min": 0,
            "transbordos": 0,
            "rutas_usadas": [],
            "recargas": [mejor_pt["nombre"]],
            "tipo_recarga": "PUNTO_EXTERNO",
            "metodo_pago": "tarjeta",
            "costo_total": 0.0,
            "saldo_final": MONTO_RECARGA,
            "caminata_total_m": round(dist_km * 1000),
            "caminata_tiempo_min": max(1.0, tiempo_min),
            "caminata_detalle": [
                {
                    "desde": "Tu ubicación",
                    "hacia": f"Punto de recarga: {mejor_pt['nombre']}",
                    "distancia_m": round(dist_km * 1000),
                    "tiempo_min": max(1.0, tiempo_min),
                    "coords_origen": [lat_u, lng_u],
                    "coords_destino": [mejor_pt["lat"], mejor_pt["lng"]],
                }
            ],
            "pasos": [],
        }