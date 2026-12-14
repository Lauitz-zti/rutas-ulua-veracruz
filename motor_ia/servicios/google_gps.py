import json
import urllib.request


class OSRMGPSService:
    def obtener_polilinea_calles(self, origen: tuple, destino: tuple) -> str:
        """
        Obtiene la polilinea codificada siguiendo las calles reales mediante OSRM
        (sin API Key) para guardarla en SQLite al importar datos reales.
        """
        url = (
            f"https://router.project-osrm.org/route/v1/driving/"
            f"{origen[1]},{origen[0]};{destino[1]},{destino[0]}"
            f"?overview=full&geometries=polyline"
        )
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                data = json.loads(resp.read().decode())
                if data.get("routes"):
                    return data["routes"][0]["geometry"]
        except Exception:
            pass
        return ""