import json
import math
from datetime import time
from pathlib import Path

from datos.bd.conection import SessionLocal, inicializar_bd
from datos.bd.models import (
    EventoEstocastico,
    HorarioOperacion,
    Parada,
    RutaUlua,
    TramoRuta,
    Usuario,
)

CARPETA_CARGA = Path(__file__).resolve().parent
ARCHIVOS_JSON = [
    CARPETA_CARGA / "Dorado.json",
    CARPETA_CARGA / "matacocuite_ulua_2.json",
]


def _distancia_km(p1, p2):
    lat1, lon1 = math.radians(p1[0]), math.radians(p1[1])
    lat2, lon2 = math.radians(p2[0]), math.radians(p2[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def _dist_seg(A, B, P):
    ax, ay = A[1], A[0]
    bx, by = B[1], B[0]
    px, py = P[1], P[0]
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return _distancia_km(A, P), 0.0
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    proy = [ay + t * dy, ax + t * dx]
    return _distancia_km(proy, P), t


def _proyectar_en_linea(linea, p):
    P = (p["lat"], p["lng"])
    mejor = min(
        range(len(linea) - 1),
        key=lambda i: _dist_seg(linea[i], linea[i + 1], P)[0],
    )
    d, t = _dist_seg(linea[mejor], linea[mejor + 1], P)
    return d, mejor + t


def _recorte(linea, a, b):
    """Extrae todos los vértices viales de `linea` comprendidos entre las paradas `a` y `b`."""
    da, pos_a = _proyectar_en_linea(linea, a)
    db, pos_b = _proyectar_en_linea(linea, b)
    if da > 1.5 or db > 1.5 or pos_b <= pos_a:
        return [[a["lat"], a["lng"]], [b["lat"], b["lng"]]]
    i_start = int(math.floor(pos_a)) + 1
    i_end = int(math.floor(pos_b))
    medio = [list(v) for v in linea[i_start:i_end + 1]]
    return [[a["lat"], a["lng"]], *medio, [b["lat"], b["lng"]]]


def _elegir_trazo_para_paradas(trazos, stops):
    mejor_linea = trazos[0]
    mejor_score = -1
    for t in trazos:
        for cand in (t, list(reversed(t))):
            proys = [_proyectar_en_linea(cand, p) for p in stops]
            cercanas = sum(1 for d, _ in proys if d < 0.5)
            crecientes = sum(1 for k in range(len(proys) - 1) if proys[k + 1][1] > proys[k][1])
            score = cercanas * 2 + crecientes
            if score > mejor_score:
                mejor_score = score
                mejor_linea = cand
    return mejor_linea


def poblar_base_datos():
    inicializar_bd()
    db = SessionLocal()

    if db.query(Parada).first():
        print("La base de datos ya tiene datos. Borra 'datos/ulua_veracruz.db' para regenerarla.")
        db.close()
        return

    db.add(Usuario(nombre="Pasajero Veracruz", email="pasajero@veracruz.mx", password_hash="demo123"))
    db.flush()

    rutas_json = []
    for archivo in ARCHIVOS_JSON:
        if archivo.exists():
            with archivo.open("r", encoding="utf-8") as f:
                rutas_json.extend(json.load(f))

    tramos_totales = []
    total_paradas = 0

    with (CARPETA_CARGA / "paradas_oficiales.json").open(encoding="utf-8-sig") as f:
        oficiales = json.load(f)

    trazos = [r[s]["linea"] for r in rutas_json for s in ("ida", "regreso")]
    colores = {r["num"]: r["color"] for r in rutas_json}

    for codigo, stops in oficiales.items():
        num = int(codigo.split("_")[1])
        linea = _elegir_trazo_para_paradas(trazos, stops)
        ruta = RutaUlua(
            codigo_ruta=codigo,
            nombre=f"Ulúa {num} → {stops[-1]['nombre']}",
            color_hex=colores[num],
            costo_pasaje=13.0,
            frecuencia_estimada_min=10 if num in (3, 8) else 12,
        )
        db.add(ruta)
        db.flush()
        db.add(
            HorarioOperacion(
                id_ruta=ruta.id_ruta,
                tipo_dia="LUN_VIE",
                hora_primer_salida=time(5, 30),
                hora_ultimo_descenso=time(23, 0),
            )
        )

        ids = []
        for i, p in enumerate(stops):
            parada = Parada(
                codigo_parada=f"{codigo}_{i:03d}",
                nombre=p["nombre"],
                referencia=ruta.nombre,
                latitud=p["lat"],
                longitud=p["lng"],
                es_oficial=True,
                zona="Veracruz",
            )
            db.add(parada)
            db.flush()
            ids.append(parada.id_parada)
        total_paradas += len(ids)

        for i in range(len(stops) - 1):
            a, b = stops[i], stops[i + 1]
            forma = _recorte(linea, a, b)
            km = sum(_distancia_km(x, y) for x, y in zip(forma, forma[1:]))
            tramos_totales.append(
                TramoRuta(
                    id_ruta=ruta.id_ruta,
                    orden_secuencia=i + 1,
                    parada_origen_id=ids[i],
                    parada_destino_id=ids[i + 1],
                    tiempo_traslado_min=max(b["tiempo_desde_anterior_min"], 0.5),
                    distancia_km=round(km, 3),
                    polilinea_codificada=json.dumps(forma),
                )
            )

    db.add_all(tramos_totales)
    db.flush()

    if len(tramos_totales) > 80:
        db.add(
            EventoEstocastico(
                id_tramo=tramos_totales[80].id_tramo,
                id_ruta=tramos_totales[80].id_ruta,
                tipo_evento="TRAFICO_EJERCITO_MEXICANO",
                multiplicador_tiempo=1.85,
                probabilidad_ocurrencia=0.50,
            )
        )

    db.commit()
    db.close()
    print(f"Listo: 8 recorridos, {total_paradas} paradas oficiales y {len(tramos_totales)} tramos.")


if __name__ == "__main__":
    poblar_base_datos()