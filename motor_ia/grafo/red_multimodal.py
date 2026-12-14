"""Construye el grafo dirigido multimodal en NetworkX uniendo paradas a pie,
abordajes, tramos de camión y transbordos entre rutas Ulúa."""
import json
import math
import networkx as nx


#calcular la distancia real en kilómetros sobre la curvatura terrestre entre dos pares de coordenadas
def distancia_haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radio_tierra_km = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlon / 2) ** 2
    )
    return 2 * radio_tierra_km * math.asin(math.sqrt(a))


class RedMultimodalUlua:
    def __init__(self, red_datos: dict = None, radio_transbordo_m: int = 250):
        self.grafo = nx.DiGraph()
        self.paradas = {}
        self.rutas_info = {}
        self.radio_transbordo_km = radio_transbordo_m / 1000.0
        if red_datos is not None:
            self.construir_desde_diccionario(red_datos) #llama al diccionario de paradas(paradas_oficiales.jso) y rutas para construir el grafo

    def construir_desde_diccionario(self, red: dict):
        """Construye el grafo multimodal a partir de una estructura en memoria
        con llaves 'paradas' y 'rutas', sin depender de motores de base de datos."""
        self.grafo.clear()
        self.paradas = {p["id_parada"]: p for p in red.get("paradas", [])}
        self.rutas_info.clear()
        ruta_por_parada = {}

        for pid, p in self.paradas.items():
            #Creamos el nodo de la parada a pie (para transbordos) y lo agregamos al grafo
            self.grafo.add_node((pid, "PIE"), lat=p["lat"], lng=p["lng"], nombre=p["nombre"])

        # Aristas de rutas Ulúa (abordaje, recorrido y descenso)
        for ruta in red.get("rutas", []):
            r_id = ruta["id_ruta"]
            self.rutas_info[r_id] = ruta
            espera = ruta["frecuencia_min"] / 2.0

            for tramo in ruta["tramos"]:
                u_id, v_id = tramo["origen_id"], tramo["destino_id"]
                if u_id not in self.paradas or v_id not in self.paradas:
                    continue

                ruta_por_parada[u_id] = r_id #nodo origen de la ruta
                ruta_por_parada[v_id] = r_id #nodo destino de la ruta

                nodo_u, nodo_v = (u_id, r_id), (v_id, r_id)
                self.grafo.add_node(nodo_u, lat=self.paradas[u_id]["lat"], lng=self.paradas[u_id]["lng"])
                self.grafo.add_node(nodo_v, lat=self.paradas[v_id]["lat"], lng=self.paradas[v_id]["lng"])

                polilinea = tramo.get("polilinea")
                if isinstance(polilinea, str):
                    polilinea = json.loads(polilinea or "null")

                #Creamos las aristas de la ruta: abordaje, recorrido y descenso
                self.grafo.add_edge(
                    nodo_u,
                    nodo_v,
                    tipo="CAMION",
                    id_tramo=tramo["id_tramo"],
                    id_ruta=r_id,
                    nombre_ruta=ruta["nombre"],
                    color_hex=ruta.get("color", "#0f766e"),
                    tiempo_base=tramo["tiempo_traslado_min"],
                    tiempo_actual=tramo["tiempo_traslado_min"],
                    costo=0.0,
                    distancia_km=tramo["distancia_km"] or 0.0,
                    polilinea=polilinea,
                )
                self.grafo.add_edge(
                    (u_id, "PIE"),
                    nodo_u,
                    tipo="ABORDAJE",
                    id_ruta=r_id,
                    nombre_ruta=ruta["nombre"],
                    color_hex=ruta.get("color", "#0f766e"),
                    tiempo_base=espera,
                    tiempo_actual=espera,
                    costo=ruta["costo_pasaje"],
                    distancia_km=0.0,
                )
                self.grafo.add_edge(
                    nodo_v,
                    (v_id, "PIE"),
                    tipo="DESCENSO",
                    id_ruta=r_id,
                    nombre_ruta=ruta["nombre"],
                    color_hex=ruta.get("color", "#0f766e"),
                    tiempo_base=1.0,
                    tiempo_actual=1.0,
                    costo=0.0,
                    distancia_km=0.0,
                )

        # Enlaces internos de transbordo entre paradas cercanas de rutas distintas
        ids_paradas = list(self.paradas.keys())
        for i in range(len(ids_paradas)):

            #Compara todas las paradas con todas las demás paradas para ver si están dentro del radio de transbordo
            id1 = ids_paradas[i]
            p1 = self.paradas[id1]
            for j in range(i + 1, len(ids_paradas)):
                id2 = ids_paradas[j]

                if ruta_por_parada.get(id1) == ruta_por_parada.get(id2): #evitar transbordo entre paradas de la misma ruta
                    continue

                #evalua la distancia entre las paradas y si es menor al radio de transbordo, crea un enlace de transbordo
                p2 = self.paradas[id2]
                dist_km = distancia_haversine_km(p1["lat"], p1["lng"], p2["lat"], p2["lng"])
                if dist_km <= self.radio_transbordo_km:

                    #calcula el tiempo de transbordo a pie (en minutos) 
                    #considerando velocidad promedio de 4.5 km/h y 3 minutos adicionales para abordar
                    tiempo_transbordo = (dist_km / 4.5) * 60.0 + 3.0 

                    #aqui se crean las aristas de transbordo entre las paradas cercanas
                    #si se necesita ir vuelta, se crean dos aristas (ida y vuelta) entre las paradas
                    for u, v in [(id1, id2), (id2, id1)]:
                        self.grafo.add_edge(
                            (u, "PIE"),
                            (v, "PIE"),
                            tipo="TRANSBORDO",
                            tiempo_base=tiempo_transbordo,
                            tiempo_actual=tiempo_transbordo * 1.5,
                            tiempo_real_min=tiempo_transbordo,
                            costo=0.0,
                            distancia_km=dist_km,
                        )