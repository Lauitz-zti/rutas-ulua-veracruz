from datetime import time
from typing import Dict, List, Optional
from sqlalchemy.orm import Session, joinedload
from .models import (
    EventoEstocastico,
    HistorialViaje,
    HorarioOperacion,
    Parada,
    RutaUlua,
    TramoRuta,
    Usuario,
)


class UluaRepository:
    def __init__(self, db: Session):
        self.db = db

    # --- PARADAS ---
    def obtener_paradas(self, solo_oficiales: bool = True) -> List[Dict]:
        query = self.db.query(Parada)
        if solo_oficiales:
            query = query.filter(Parada.es_oficial.is_(True))
        paradas = query.all()
        return [
            {
                "id_parada": p.id_parada,
                "codigo": p.codigo_parada,
                "nombre": p.nombre,
                "referencia": p.referencia,
                "lat": p.latitud,
                "lng": p.longitud,
                "es_oficial": p.es_oficial,
                "zona": p.zona,
            }
            for p in paradas
        ]

    # --- RED DE TRANSPORTE COMPLETA PARA EL GRAFO ---
    def obtener_red_transporte_activa(self, tipo_dia: str = "LUN_VIE") -> Dict:
        """
        Devuelve paradas oficiales, rutas activas, sus tramos ordenados
        y horarios operativos listos para construir el grafo multimodal.
        """
        paradas = self.obtener_paradas(solo_oficiales=False)
        rutas_db = (
            self.db.query(RutaUlua)
            .options(joinedload(RutaUlua.tramos), joinedload(RutaUlua.horarios))
            .filter(RutaUlua.activa.is_(True))
            .all()
        )

        rutas_formateadas = []
        for r in rutas_db:
            horario_dia = next((h for h in r.horarios if h.tipo_dia == tipo_dia), None)
            rutas_formateadas.append(
                {
                    "id_ruta": r.id_ruta,
                    "codigo_ruta": r.codigo_ruta,
                    "nombre": r.nombre,
                    "costo_pasaje": r.costo_pasaje,
                    "frecuencia_min": r.frecuencia_estimada_min,
                    "hora_inicio": horario_dia.hora_primer_salida if horario_dia else time(5, 30),
                    "hora_fin": horario_dia.hora_ultimo_descenso if horario_dia else time(22, 30),
                    "tramos": [
                        {
                            "id_tramo": t.id_tramo,
                            "orden": t.orden_secuencia,
                            "origen_id": t.parada_origen_id,
                            "destino_id": t.parada_destino_id,
                            "tiempo_traslado_min": t.tiempo_traslado_min,
                            "tiempo_espera_min": t.tiempo_espera_parada_min,
                            "distancia_km": t.distancia_km,
                            "polilinea": t.polilinea_codificada,
                        }
                        for t in r.tramos
                    ],
                }
            )

        return {"paradas": paradas, "rutas": rutas_formateadas}

    # --- EVENTOS ESTOCÁSTICOS ---
    def obtener_eventos_activos(self) -> List[Dict]:
        eventos = self.db.query(EventoEstocastico).filter(EventoEstocastico.activo.is_(True)).all()
        return [
            {
                "id_evento": e.id_evento,
                "id_tramo": e.id_tramo,
                "id_ruta": e.id_ruta,
                "tipo_evento": e.tipo_evento,
                "multiplicador_tiempo": e.multiplicador_tiempo,
                "probabilidad": e.probabilidad_ocurrencia,
            }
            for e in eventos
        ]

    # --- USUARIOS E HISTORIAL ---
    def obtener_usuario_por_email(self, email: str) -> Optional[Usuario]:
        return self.db.query(Usuario).filter(Usuario.email == email).first()

    def guardar_viaje_historial(
        self,
        id_usuario: int,
        parada_inicio_id: int,
        parada_fin_id: int,
        hora_salida: time,
        hora_descenso: time,
        costo_total: float,
        tiempo_total_min: float,
        num_transbordos: int = 0,
        es_favorito: bool = False,
    ) -> HistorialViaje:
        viaje = HistorialViaje(
            id_usuario=id_usuario,
            parada_inicio_id=parada_inicio_id,
            parada_fin_id=parada_fin_id,
            hora_salida_solicitada=hora_salida,
            hora_descenso_estimada=hora_descenso,
            costo_total=costo_total,
            tiempo_total_min=tiempo_total_min,
            num_transbordos=num_transbordos,
            es_favorito=es_favorito,
        )
        self.db.add(viaje)
        self.db.commit()
        self.db.refresh(viaje)
        return viaje

    # --- RUTAS DETALLADAS PARA API ---
    def obtener_rutas_detalladas(self) -> List[Dict]:
        rutas_db = (
            self.db.query(RutaUlua)
            .options(joinedload(RutaUlua.tramos).joinedload(TramoRuta.origen))
            .options(joinedload(RutaUlua.tramos).joinedload(TramoRuta.destino))
            .filter(RutaUlua.activa.is_(True))
            .all()
        )
        resultado = []
        for r in rutas_db:
            paradas_ruta = []
            vistas = set()
            tramos_list = []
            for t in r.tramos:
                for p in (t.origen, t.destino):
                    if p.es_oficial and p.id_parada not in vistas:
                        vistas.add(p.id_parada)
                        paradas_ruta.append({
                            "id_parada": p.id_parada,
                            "nombre": p.nombre,
                            "lat": p.latitud,
                            "lng": p.longitud,
                        })
                tramos_list.append({
                    "id_tramo": t.id_tramo,
                    "origen": [t.origen.latitud, t.origen.longitud],
                    "destino": [t.destino.latitud, t.destino.longitud],
                    "tiempo_min": t.tiempo_traslado_min,
                    "polilinea": t.polilinea_codificada,
                })
            resultado.append({
                "id_ruta": r.id_ruta,
                "codigo": r.codigo_ruta,
                "nombre": r.nombre,
                "color": r.color_hex,
                "costo": r.costo_pasaje,
                "paradas": paradas_ruta,
                "tramos": tramos_list,
            })
        return resultado

    def obtener_rutas_detalladas(self) -> List[Dict]:
        rutas_db = (
            self.db.query(RutaUlua)
            .options(joinedload(RutaUlua.tramos).joinedload(TramoRuta.origen))
            .options(joinedload(RutaUlua.tramos).joinedload(TramoRuta.destino))
            .filter(RutaUlua.activa.is_(True))
            .all()
        )
        resultado = []
        for r in rutas_db:
            paradas_ruta = []
            vistas = set()
            tramos_list = []
            for t in r.tramos:
                for p in (t.origen, t.destino):
                    if p.es_oficial and p.id_parada not in vistas:
                        vistas.add(p.id_parada)
                        paradas_ruta.append({
                            "id_parada": p.id_parada,
                            "nombre": p.nombre,
                            "lat": p.latitud,
                            "lng": p.longitud,
                        })
                tramos_list.append({
                    "id_tramo": t.id_tramo,
                    "origen": [t.origen.latitud, t.origen.longitud],
                    "destino": [t.destino.latitud, t.destino.longitud],
                    "tiempo_min": t.tiempo_traslado_min,
                    "polilinea": t.polilinea_codificada,
                })
            resultado.append({
                "id_ruta": r.id_ruta,
                "codigo": r.codigo_ruta,
                "nombre": r.nombre,
                "color": r.color_hex,
                "costo": r.costo_pasaje,
                "paradas": paradas_ruta,
                "tramos": tramos_list,
            })
        return resultado