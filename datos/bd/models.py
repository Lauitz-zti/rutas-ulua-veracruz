""""Define las 7 tablas relacionales con SQLAlchemy: usuarios, paradas oficiales/no oficiales, rutas Ulúa
horarios de operación, tramos con polilínea GPS, historial de viajes y eventos estocásticos."""

from datetime import datetime
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from .conection import Base


class Usuario(Base):
    __tablename__ = "usuarios"

    id_usuario = Column(Integer, primary_key=True, autoincrement=True)
    nombre = Column(String(100), nullable=False)
    email = Column(String(120), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    presupuesto_default = Column(Float, default=30.0)
    max_caminata_metros = Column(Integer, default=500)
    rol = Column(String(20), default="pasajero")  # 'pasajero' o 'admin'
    creado_en = Column(DateTime, default=datetime.utcnow)

    viajes = relationship("HistorialViaje", back_populates="usuario", cascade="all, delete-orphan")


class Parada(Base):
    __tablename__ = "paradas"

    id_parada = Column(Integer, primary_key=True, autoincrement=True)
    codigo_parada = Column(String(30), unique=True, nullable=False)
    nombre = Column(String(120), nullable=False)
    referencia = Column(String(200))
    latitud = Column(Float, nullable=False)
    longitud = Column(Float, nullable=False)
    es_oficial = Column(Boolean, default=True, nullable=False)  # True = Sin multa de tránsito
    zona = Column(String(60))


class RutaUlua(Base):
    __tablename__ = "rutas_ulua"

    id_ruta = Column(Integer, primary_key=True, autoincrement=True)
    codigo_ruta = Column(String(30), unique=True, nullable=False)
    nombre = Column(String(100), nullable=False)
    color_hex = Column(String(10), default="#0284c7")  # Nuevo: color de la ruta en el mapa
    costo_pasaje = Column(Float, nullable=False)
    frecuencia_estimada_min = Column(Integer, default=12)
    activa = Column(Boolean, default=True)
 
    tramos = relationship(
        "TramoRuta",
        back_populates="ruta",
        order_by="TramoRuta.orden_secuencia",
        cascade="all, delete-orphan",
    )
    horarios = relationship(
        "HorarioOperacion",
        back_populates="ruta",
        cascade="all, delete-orphan",
    )


class HorarioOperacion(Base):
    __tablename__ = "horarios_operacion"

    id_horario = Column(Integer, primary_key=True, autoincrement=True)
    id_ruta = Column(Integer, ForeignKey("rutas_ulua.id_ruta", ondelete="CASCADE"), nullable=False)
    tipo_dia = Column(String(20), nullable=False)  # 'LUN_VIE', 'SABADO', 'DOMINGO'
    hora_primer_salida = Column(Time, nullable=False)
    hora_ultimo_descenso = Column(Time, nullable=False)

    ruta = relationship("RutaUlua", back_populates="horarios")


class TramoRuta(Base):
    __tablename__ = "tramos_ruta"
    __table_args__ = (UniqueConstraint("id_ruta", "orden_secuencia", name="uq_ruta_secuencia"),)

    id_tramo = Column(Integer, primary_key=True, autoincrement=True)
    id_ruta = Column(Integer, ForeignKey("rutas_ulua.id_ruta", ondelete="CASCADE"), nullable=False)
    orden_secuencia = Column(Integer, nullable=False)
    parada_origen_id = Column(Integer, ForeignKey("paradas.id_parada"), nullable=False)
    parada_destino_id = Column(Integer, ForeignKey("paradas.id_parada"), nullable=False)
    tiempo_traslado_min = Column(Float, nullable=False)
    tiempo_espera_parada_min = Column(Float, default=1.0)
    distancia_km = Column(Float)
    polilinea_codificada = Column(Text)

    ruta = relationship("RutaUlua", back_populates="tramos")
    origen = relationship("Parada", foreign_keys=[parada_origen_id])
    destino = relationship("Parada", foreign_keys=[parada_destino_id])


class HistorialViaje(Base):
    __tablename__ = "historial_viajes"

    id_viaje = Column(Integer, primary_key=True, autoincrement=True)
    id_usuario = Column(Integer, ForeignKey("usuarios.id_usuario", ondelete="CASCADE"), nullable=False)
    parada_inicio_id = Column(Integer, ForeignKey("paradas.id_parada"), nullable=False)
    parada_fin_id = Column(Integer, ForeignKey("paradas.id_parada"), nullable=False)
    hora_salida_solicitada = Column(Time, nullable=False)
    hora_descenso_estimada = Column(Time, nullable=False)
    costo_total = Column(Float, nullable=False)
    tiempo_total_min = Column(Float, nullable=False)
    num_transbordos = Column(Integer, default=0)
    es_favorito = Column(Boolean, default=False)
    fecha_consulta = Column(DateTime, default=datetime.utcnow)

    usuario = relationship("Usuario", back_populates="viajes")


class EventoEstocastico(Base):
    __tablename__ = "eventos_estocasticos"

    id_evento = Column(Integer, primary_key=True, autoincrement=True)
    id_tramo = Column(Integer, ForeignKey("tramos_ruta.id_tramo", ondelete="CASCADE"), nullable=True)
    id_ruta = Column(Integer, ForeignKey("rutas_ulua.id_ruta", ondelete="CASCADE"), nullable=True)
    tipo_evento = Column(String(50), nullable=False)  # 'TRAFICO_PESADO', 'DESVIO_VIAL', 'FALLA_UNIDAD'
    multiplicador_tiempo = Column(Float, default=1.5)
    probabilidad_ocurrencia = Column(Float, default=0.15)
    activo = Column(Boolean, default=True)