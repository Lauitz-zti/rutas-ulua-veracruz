"""Restricciones (CSP) y parámetros operativos del sistema Ulúa."""
from datetime import datetime, time, timedelta

TARIFA_TARJETA = 13.0
TARIFA_EFECTIVO = 15.0
MONTO_RECARGA = 50.0
VELOCIDAD_PEATON_KMH = 4.5


def costo_abordaje(metodo_pago: str = "tarjeta") -> float:
    return TARIFA_EFECTIVO if metodo_pago == "efectivo" else TARIFA_TARJETA


def puede_abordar(ruta, saldo: float, hora_salida: time, minutos: float, metodo_pago: str = "tarjeta") -> bool:
    hora = (datetime.combine(datetime.today(), hora_salida) + timedelta(minutes=minutos)).time()
    tarifa = costo_abordaje(metodo_pago)
    return saldo >= tarifa and ruta["hora_inicio"] <= hora <= ruta["hora_fin"]