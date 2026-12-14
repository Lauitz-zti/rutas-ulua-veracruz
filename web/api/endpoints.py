from datetime import datetime
import json
import ssl
import urllib.request
from flask import Flask, jsonify, render_template, request
from datos.bd.conection import SessionLocal, inicializar_bd
from datos.bd.repository import UluaRepository
from motor_ia.grafo.red_multimodal import RedMultimodalUlua, distancia_haversine_km
from motor_ia.algoritmos.busqueda_astar import BuscadorRutasAStar, RECARGAS
from motor_ia.algoritmos.estocastico import (
    bloquear_tramos,
    bloquear_por_coordenada,
    restaurar_red_normal,
)

app = Flask(
    __name__,
    template_folder="../interfaz",
    static_folder="../interfaz",
    static_url_path="/static",
)

inicializar_bd()

def _cargar_red_desde_bd(tipo_dia: str = "LUN_VIE") -> RedMultimodalUlua:
    db = SessionLocal()
    try:
        repo = UluaRepository(db)
        datos_red = repo.obtener_red_transporte_activa(tipo_dia=tipo_dia)
    finally:
        db.close()
    return RedMultimodalUlua(red_datos=datos_red, radio_transbordo_m=250)

red_ulua = _cargar_red_desde_bd(tipo_dia="LUN_VIE")
buscador = BuscadorRutasAStar(red_ulua)
puntos_bloqueo_mapa = []


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/rutas", methods=["GET"])
def listar_rutas():
    db = SessionLocal()
    try:
        repo = UluaRepository(db)
        return jsonify({"ok": True, "rutas": repo.obtener_rutas_detalladas()})
    finally:
        db.close()


@app.route("/api/paradas", methods=["GET"])
def listar_paradas():
    db = SessionLocal()
    try:
        repo = UluaRepository(db)
        return jsonify({"ok": True, "paradas": repo.obtener_paradas(solo_oficiales=True)})
    finally:
        db.close()


@app.route("/api/buscar-ruta", methods=["POST"])
def buscar_ruta():
    datos = request.get_json() or {}
    try:
        origen_id = int(datos["origen_id"]) if datos.get("origen_id") else None
        destino_id = int(datos["destino_id"]) if datos.get("destino_id") else None
        usuario_coords = tuple(datos["usuario_coords"]) if datos.get("usuario_coords") else None
        destino_coords = tuple(datos["destino_coords"]) if datos.get("destino_coords") else None
        hora_str = datos.get("hora_salida")
        hora_salida = datetime.strptime(hora_str, "%H:%M").time() if hora_str else None
        metodo_pago = datos.get("metodo_pago", "tarjeta")
        saldo = float(datos.get("saldo", 50))
    except (ValueError, TypeError) as e:
        return jsonify({"exito": False, "motivo": f"Datos inválidos: {e}"}), 400

    if origen_id and destino_id and origen_id == destino_id:
        return jsonify({"exito": False, "motivo": "Ya te encuentras en la parada de destino."})

    resultado = buscador.buscar(
        destino_id=destino_id,
        origen_id=origen_id,
        usuario_coords=usuario_coords,
        destino_coords=destino_coords,
        hora_salida=hora_salida,
        saldo=saldo,
        metodo_pago=metodo_pago,
        permitir_recarga_abordo=bool(datos.get("permitir_recarga_abordo", True)),
        puntos_bloqueados=list(puntos_bloqueo_mapa),
    )
    return jsonify(resultado)


@app.route("/api/incidentes", methods=["POST"])
def incidentes():
    ids = (request.get_json() or {}).get("tramos", [])
    return jsonify({"ok": True, "bloqueados": bloquear_tramos(red_ulua.grafo, ids)})


@app.route("/api/incidentes-punto", methods=["POST"])
def incidentes_punto():
    datos = request.get_json(silent=True) or {}
    lat = float(datos["lat"])
    lng = float(datos["lng"])
    puntos_bloqueo_mapa.append((lat, lng))
    bloqueados = bloquear_por_coordenada(red_ulua.grafo, lat, lng)
    return jsonify({"ok": True, "bloqueados": bloqueados, "total_puntos": len(puntos_bloqueo_mapa)})


@app.route("/api/recargas", methods=["GET"])
def recargas():
    return jsonify(RECARGAS)


@app.route("/api/restaurar", methods=["POST"])
def restaurar():
    puntos_bloqueo_mapa.clear()
    restaurar_red_normal(red_ulua.grafo)
    return jsonify({"ok": True})


@app.route("/api/caminar", methods=["GET"])
def camino_peatonal():
    try:
        lat1 = float(request.args["lat1"])
        lng1 = float(request.args["lng1"])
        lat2 = float(request.args["lat2"])
        lng2 = float(request.args["lng2"])
    except (KeyError, ValueError):
        return jsonify({"ok": False}), 400

    ctx = ssl._create_unverified_context()
    servidores = [
        f"https://routing.openstreetmap.de/routed-foot/route/v1/foot/{lng1},{lat1};{lng2},{lat2}?overview=full&geometries=geojson",
        f"https://router.project-osrm.org/route/v1/driving/{lng1},{lat1};{lng2},{lat2}?overview=full&geometries=geojson",
    ]

    for url in servidores:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8, context=ctx) as resp:
                data = json.loads(resp.read().decode())
                if data.get("routes"):
                    ruta = data["routes"][0]
                    coords = [[c[1], c[0]] for c in ruta["geometry"]["coordinates"]]
                    dist_m = round(ruta["distance"])
                    return jsonify({
                        "coords": coords,
                        "distancia_m": dist_m,
                        "duracion_min": max(1, round((dist_m / 1000.0 / 4.5) * 60)),
                    })
        except Exception:
            continue

    dist_recta_m = distancia_haversine_km(lat1, lng1, lat2, lng2) * 1000.0
    return jsonify({
        "coords": [[lat1, lng1], [lat2, lng2]],
        "distancia_m": round(dist_recta_m),
        "duracion_min": max(1, round((dist_recta_m / 1000.0 / 4.5) * 60)),
    })

@app.route("/api/ir-a-recargar", methods=["POST"])
def ir_a_recargar():
    datos = request.get_json(silent=True) or {}
    coords = tuple(datos["usuario_coords"]) if datos.get("usuario_coords") else None
    return jsonify(buscador.buscar_punto_recarga_cercano(coords))