from datetime import time
# Nota: si tu archivo se llama 'connection.py' con doble 'n', ajusta el import
from datos.bd.conection import SessionLocal, inicializar_bd
from datos.bd.models import (
    EventoEstocastico,
    HorarioOperacion,
    Parada,
    RutaUlua,
    TramoRuta,
    Usuario,
)


def poblar_base_datos():
    inicializar_bd()
    db = SessionLocal()

    # Evitar duplicados si el script se corre dos veces
    if db.query(Parada).first():
        print("La base de datos ya contiene datos. Si quieres reiniciar, borra 'ulua_veracruz.db' y vuelve a correr.")
        db.close()
        return

    # 1. Usuarios de prueba
    usuarios = [
        Usuario(
            nombre="Estudiante UV",
            email="pasajero@veracruz.mx",
            password_hash="hash_demo_123",
            presupuesto_default=30.0,
            max_caminata_metros=600,
            rol="pasajero",
        ),
        Usuario(
            nombre="Equipo Recoleccion",
            email="admin@ulua.mx",
            password_hash="hash_admin_123",
            rol="admin",
        ),
    ]
    db.add_all(usuarios)
    db.flush()

    # 2. Paradas en Veracruz - Boca del Río (incluye 1 no oficial para probar el filtro de multas)
    paradas_data = [
        Parada(codigo_parada="VER_ZOCALO", nombre="Zócalo / Malecón", referencia="Bahía frente a Gran Café", latitud=19.2006, longitud=-96.1385, es_oficial=True, zona="Centro"),
        Parada(codigo_parada="VER_ZAMORA", nombre="Parque Zamora / Díaz Mirón", referencia="Parabús oficial Av. Díaz Mirón", latitud=19.1925, longitud=-96.1370, es_oficial=True, zona="Centro"),
        Parada(codigo_parada="VER_ACUARIO", nombre="Acuario de Veracruz", referencia="Bahía sobre Blvd. Ávila Camacho", latitud=19.1852, longitud=-96.1245, es_oficial=True, zona="Costa"),
        Parada(codigo_parada="VER_CRUCERO_PROHIBIDO", nombre="Esquina sin bahía (Zona Multa)", referencia="Cruce peligroso sin parada", latitud=19.1750, longitud=-96.1200, es_oficial=False, zona="Costa"),
        Parada(codigo_parada="VER_EJERCITO", nombre="Av. Ejército Mexicano", referencia="Frente a plaza comercial", latitud=19.1520, longitud=-96.1180, es_oficial=True, zona="Sur"),
        Parada(codigo_parada="BOC_AMERICAS", nombre="Plaza Américas", referencia="Parabús sobre Ruiz Cortines", latitud=19.1415, longitud=-96.1048, es_oficial=True, zona="Boca del Río"),
        Parada(codigo_parada="BOC_UV_MOCAMBO", nombre="Campus UV Mocambo", referencia="Entrada principal Calz. Juan Pablo II", latitud=19.1565, longitud=-96.1125, es_oficial=True, zona="Boca del Río"),
        Parada(codigo_parada="BOC_CENTRO", nombre="Cabecera Boca del Río", referencia="Palacio Municipal", latitud=19.1065, longitud=-96.1060, es_oficial=True, zona="Boca del Río"),
    ]
    db.add_all(paradas_data)
    db.flush()
    p = {parada.codigo_parada: parada.id_parada for parada in paradas_data}

    # 3. Rutas Ulúa ficticias pero conectadas para permitir transbordos
    ruta_blvd = RutaUlua(codigo_ruta="ULUA_BLVD", nombre="Ulúa - Circuito Boulevard", costo_pasaje=15.0, frecuencia_estimada_min=10)
    ruta_dm = RutaUlua(codigo_ruta="ULUA_DM", nombre="Ulúa - Díaz Mirón / Mocambo", costo_pasaje=15.0, frecuencia_estimada_min=12)
    ruta_boca = RutaUlua(codigo_ruta="ULUA_BOCA", nombre="Ulúa - Ejército Mexicano / Boca", costo_pasaje=15.0, frecuencia_estimada_min=15)
    db.add_all([ruta_blvd, ruta_dm, ruta_boca])
    db.flush()

    # 4. Horarios de operación (para validar hora de descenso en CSP)
    for r in [ruta_blvd, ruta_dm, ruta_boca]:
        db.add(HorarioOperacion(id_ruta=r.id_ruta, tipo_dia="LUN_VIE", hora_primer_salida=time(5, 30), hora_ultimo_descenso=time(22, 30)))
        db.add(HorarioOperacion(id_ruta=r.id_ruta, tipo_dia="SABADO", hora_primer_salida=time(6, 0), hora_ultimo_descenso=time(22, 0)))

    # 5. Tramos dirigidos (secuencia de paradas)
    tramos = [
        # Ruta 1: Zócalo -> Acuario -> Plaza Américas -> Boca Centro
        TramoRuta(id_ruta=ruta_blvd.id_ruta, orden_secuencia=1, parada_origen_id=p["VER_ZOCALO"], parada_destino_id=p["VER_ACUARIO"], tiempo_traslado_min=9.0, distancia_km=2.8),
        TramoRuta(id_ruta=ruta_blvd.id_ruta, orden_secuencia=2, parada_origen_id=p["VER_ACUARIO"], parada_destino_id=p["BOC_AMERICAS"], tiempo_traslado_min=16.0, distancia_km=5.4),
        TramoRuta(id_ruta=ruta_blvd.id_ruta, orden_secuencia=3, parada_origen_id=p["BOC_AMERICAS"], parada_destino_id=p["BOC_CENTRO"], tiempo_traslado_min=12.0, distancia_km=4.1),

        # Ruta 2: Zócalo -> Zamora -> UV Mocambo -> Plaza Américas (cruza con Ruta 1 y 3)
        TramoRuta(id_ruta=ruta_dm.id_ruta, orden_secuencia=1, parada_origen_id=p["VER_ZOCALO"], parada_destino_id=p["VER_ZAMORA"], tiempo_traslado_min=6.0, distancia_km=1.5),
        TramoRuta(id_ruta=ruta_dm.id_ruta, orden_secuencia=2, parada_origen_id=p["VER_ZAMORA"], parada_destino_id=p["BOC_UV_MOCAMBO"], tiempo_traslado_min=18.0, distancia_km=5.2),
        TramoRuta(id_ruta=ruta_dm.id_ruta, orden_secuencia=3, parada_origen_id=p["BOC_UV_MOCAMBO"], parada_destino_id=p["BOC_AMERICAS"], tiempo_traslado_min=7.0, distancia_km=2.1),

        # Ruta 3: Zamora -> Ejército Mexicano -> Boca Centro
        TramoRuta(id_ruta=ruta_boca.id_ruta, orden_secuencia=1, parada_origen_id=p["VER_ZAMORA"], parada_destino_id=p["VER_EJERCITO"], tiempo_traslado_min=15.0, distancia_km=4.8),
        TramoRuta(id_ruta=ruta_boca.id_ruta, orden_secuencia=2, parada_origen_id=p["VER_EJERCITO"], parada_destino_id=p["BOC_CENTRO"], tiempo_traslado_min=14.0, distancia_km=5.3),
    ]
    db.add_all(tramos)
    db.flush()

    # 6. Eventos estocásticos de ejemplo (para probar tolerancia a fallos)
    eventos = [
        EventoEstocastico(id_tramo=tramos[1].id_tramo, id_ruta=ruta_blvd.id_ruta, tipo_evento="TRAFICO_PESADO", multiplicador_tiempo=1.8, probabilidad_ocurrencia=0.35),
        EventoEstocastico(id_tramo=tramos[4].id_tramo, id_ruta=ruta_dm.id_ruta, tipo_evento="DESVIO_VIAL", multiplicador_tiempo=2.2, probabilidad_ocurrencia=0.20),
    ]
    db.add_all(eventos)

    db.commit()
    db.close()
    print("¡Base de datos poblada exitosamente con paradas, rutas Ulúa y eventos estocásticos de prueba!")


if __name__ == "__main__":
    poblar_base_datos()