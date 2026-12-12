from pathlib import Path
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

# Calcula la ruta absoluta hacia la carpeta '1_datos/'
BASE_DATOS_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DATOS_DIR / "ulua_veracruz.db"
DATABASE_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
    echo=False,
)

# Activa el soporte estricto de llaves foráneas en SQLite
@event.listens_for(engine, "connect")
def _habilitar_foreign_keys(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def obtener_sesion():
    """Generador de sesiones para usar con bloques 'with' o inyección de dependencias."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def inicializar_bd():
    """Crea todas las tablas definidas en models.py si aún no existen."""
    from . import models  # noqa: F401
    Base.metadata.create_all(bind=engine)