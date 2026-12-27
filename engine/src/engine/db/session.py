"""Motor y sesiones SQLite (WAL) con SQLAlchemy 2 síncrono.

La base de datos vive en ``<LAINA_DATA_DIR>/laina.sqlite3`` (cero rutas fijas).
Cada conexión nueva aplica los PRAGMAs de ``docs/phase-2-architecture.md`` §3.3
y las migraciones Alembic se ejecutan de forma programática sin depender del
directorio de trabajo.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

DB_FILENAME = "laina.sqlite3"
MEMORY_DB_URL = "sqlite:///:memory:"

PRAGMAS: tuple[str, ...] = (
    "PRAGMA journal_mode=WAL",
    "PRAGMA synchronous=NORMAL",
    "PRAGMA foreign_keys=ON",
    "PRAGMA busy_timeout=5000",
)


def sqlite_url_for_path(path: Path) -> str:
    """Construye una URL SQLite válida (también en Windows) para ``path``."""
    resolved = Path(path).expanduser().resolve()
    return f"sqlite:///{resolved.as_posix()}"


def get_db_url(data_dir: Path) -> str:
    """URL de la base de datos dentro del workspace configurado."""
    return sqlite_url_for_path(Path(data_dir) / DB_FILENAME)


def _is_memory_database(engine: Engine) -> bool:
    database = engine.url.database
    return not database or database == ":memory:" or ":memory:" in str(database)


def create_db_engine(db_url: str = MEMORY_DB_URL) -> Engine:
    """Crea un ``Engine`` síncrono con los PRAGMAs de SQLite en cada conexión."""
    url = make_url(db_url)
    kwargs: dict[str, Any] = {}
    if url.get_backend_name() == "sqlite":
        kwargs["connect_args"] = {"check_same_thread": False}
        if not url.database or url.database == ":memory:":
            # Una única conexión compartida para bases de datos en memoria (pruebas).
            kwargs["poolclass"] = StaticPool

    engine = create_engine(db_url, **kwargs)

    if url.get_backend_name() == "sqlite":

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            try:
                for pragma in PRAGMAS:
                    cursor.execute(pragma)
            finally:
                cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Fábrica de sesiones cortas con objetos desligados al hacer commit."""
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def checkpoint_wal(engine: Engine) -> None:
    """Fuerza ``PRAGMA wal_checkpoint(TRUNCATE)`` en bases SQLite en archivo."""
    if engine.dialect.name != "sqlite" or _is_memory_database(engine):
        return
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")


def run_migrations(db_url: str) -> None:
    """Aplica las migraciones Alembic hasta ``head`` sin depender del CWD."""
    migrations_dir = Path(__file__).resolve().parent / "migrations"
    config = Config()
    config.set_main_option("script_location", migrations_dir.as_posix().replace("%", "%%"))
    config.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    command.upgrade(config, "head")


__all__ = [
    "DB_FILENAME",
    "MEMORY_DB_URL",
    "PRAGMAS",
    "checkpoint_wal",
    "create_db_engine",
    "create_session_factory",
    "get_db_url",
    "run_migrations",
    "sqlite_url_for_path",
]
