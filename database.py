import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

load_dotenv()

APP_ENV = os.environ.get("APP_ENV", "development").strip().lower()
_DEMO_PASSWORD_HASH = (
    "pbkdf2:sha256:1000000$HZXoyFq9sGcBofzr$"
    "9a123e6b44bdcb51d73aeac75e0032dccc25913e8579b7794ec2a556bb4d0afb"
)
_TMDB_CACHE_MAX_DAYS = 170
_ITEM_IMAGE_PLACEHOLDER = "/static/img/catalog-placeholder.svg"
_DEMO_EMAILS = (
    "fabio@ejemplo.cl",
    "bryan@ejemplo.cl",
    "diego@ejemplo.cl",
    "admin@ejemplo.cl",
)


def _ensure_password_column(conn):
    existe_usuarios = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'usuarios'"
    ).fetchone()
    if not existe_usuarios:
        return

    columnas = {fila["name"] for fila in conn.execute("PRAGMA table_info(usuarios)")}
    if "contrasena" not in columnas:
        conn.execute("ALTER TABLE usuarios ADD COLUMN contrasena TEXT")
        if APP_ENV != "production":
            conn.execute(
                "UPDATE usuarios SET contrasena = ? "
                "WHERE correo IN (?, ?, ?, ?) AND contrasena IS NULL",
                (_DEMO_PASSWORD_HASH, *_DEMO_EMAILS),
            )
        conn.commit()


def _ensure_profile_photo_column(conn):
    existe_usuarios = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'usuarios'"
    ).fetchone()
    if not existe_usuarios:
        return

    columnas = {fila["name"] for fila in conn.execute("PRAGMA table_info(usuarios)")}
    if "foto_perfil" not in columnas:
        conn.execute("ALTER TABLE usuarios ADD COLUMN foto_perfil TEXT")
        conn.commit()


def _ensure_email_verification_column(conn):
    existe_usuarios = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'usuarios'"
    ).fetchone()
    if not existe_usuarios:
        return

    columnas = {fila["name"] for fila in conn.execute("PRAGMA table_info(usuarios)")}
    if "email_verificado" not in columnas:
        conn.execute(
            "ALTER TABLE usuarios ADD COLUMN "
            "email_verificado INTEGER NOT NULL DEFAULT 1"
        )
        conn.commit()


def _ensure_account_tokens_table(conn):
    existe_usuarios = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'usuarios'"
    ).fetchone()
    if not existe_usuarios:
        return

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS account_tokens (
            id_token INTEGER PRIMARY KEY AUTOINCREMENT,
            id_usuario INTEGER NOT NULL,
            tipo TEXT NOT NULL CHECK (tipo IN ('verificacion', 'recuperacion')),
            token_hash TEXT NOT NULL UNIQUE,
            vence_en TEXT NOT NULL,
            FOREIGN KEY (id_usuario)
                REFERENCES usuarios(id_usuario) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_account_tokens_expiry
        ON account_tokens (tipo, vence_en);
        """
    )
    conn.commit()


def _ensure_item_source_columns(conn):
    existe_items = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'items'"
    ).fetchone()
    if not existe_items:
        return

    columnas = {fila["name"] for fila in conn.execute("PRAGMA table_info(items)")}
    columnas_nuevas = {
        "fuente": "TEXT",
        "id_externo": "TEXT",
        "actualizado_fuente": "TEXT",
        "ubicacion": "TEXT",
        "latitud": "REAL",
        "longitud": "REAL",
        "activo": "INTEGER NOT NULL DEFAULT 1",
        "archivado": "INTEGER NOT NULL DEFAULT 0",
    }
    for columna, tipo in columnas_nuevas.items():
        if columna not in columnas:
            conn.execute(f"ALTER TABLE items ADD COLUMN {columna} {tipo}")

    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_items_fuente_id_externo "
        "ON items (fuente, id_externo)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_items_public_category "
        "ON items (activo, archivado, categoria)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_items_public_local_coords "
        "ON items (categoria, activo, archivado, latitud, longitud)"
    )
    conn.commit()


def _disable_demo_passwords(conn):
    if APP_ENV != "production":
        return

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS app_migrations (
            version TEXT PRIMARY KEY,
            aplicado_en TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    migration = conn.execute(
        "SELECT 1 FROM app_migrations WHERE version = ?",
        ("disable-demo-accounts-v1",),
    ).fetchone()
    if migration:
        return

    existe_usuarios = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'usuarios'"
    ).fetchone()
    if not existe_usuarios:
        return

    conn.execute(
        "UPDATE usuarios SET rol = 'usuario', email_verificado = 0 "
        "WHERE correo IN (?, ?, ?, ?)",
        _DEMO_EMAILS,
    )
    for correo in _DEMO_EMAILS:
        demo_account = conn.execute(
            "SELECT id_usuario FROM usuarios WHERE correo = ? AND contrasena = ?",
            (correo, _DEMO_PASSWORD_HASH),
        ).fetchone()
        if demo_account is None:
            continue
        conn.execute(
            """
            UPDATE usuarios
            SET contrasena = ?
            WHERE id_usuario = ?
            """,
            (
                generate_password_hash(secrets.token_urlsafe(48)),
                demo_account["id_usuario"],
            ),
        )
    conn.execute(
        "INSERT INTO app_migrations (version) VALUES (?)",
        ("disable-demo-accounts-v1",),
    )
    conn.commit()


def _expire_tmdb_cache(conn):
    existe_items = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'items'"
    ).fetchone()
    if not existe_items:
        return

    cutoff = (
        datetime.now(timezone.utc) - timedelta(days=_TMDB_CACHE_MAX_DAYS)
    ).isoformat(timespec="seconds")
    conn.execute(
        """
        UPDATE items
        SET titulo = 'Contenido temporalmente no disponible',
            descripcion = '',
            imagen_url = ?,
            fuente = NULL,
            id_externo = NULL,
            actualizado_fuente = NULL,
            activo = 0
        WHERE fuente = 'tmdb'
          AND actualizado_fuente IS NOT NULL
          AND actualizado_fuente < ?
        """,
        (_ITEM_IMAGE_PLACEHOLDER, cutoff),
    )
    conn.commit()


def get_database_path():
    configured_path = os.environ.get("DATABASE_PATH", "").strip()
    if not configured_path:
        return Path(__file__).with_name("catalogo.db")

    path = Path(configured_path).expanduser()
    if not path.is_absolute():
        path = Path(__file__).parent / path
    return path


def get_connection():
    conn = sqlite3.connect(get_database_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    _ensure_password_column(conn)
    _ensure_profile_photo_column(conn)
    _ensure_email_verification_column(conn)
    _ensure_account_tokens_table(conn)
    _ensure_item_source_columns(conn)
    _expire_tmdb_cache(conn)
    _disable_demo_passwords(conn)
    return conn


def init_db():
    conn = get_connection()
    try:
        with open(
            Path(__file__).with_name("schema.sql"), "r", encoding="utf-8"
        ) as archivo:
            conn.executescript(archivo.read())
        if APP_ENV != "production":
            hay_usuarios = conn.execute(
                "SELECT 1 FROM usuarios LIMIT 1"
            ).fetchone()
            hay_items = conn.execute(
                "SELECT 1 FROM items LIMIT 1"
            ).fetchone()
            if not hay_usuarios and not hay_items:
                with open(
                    Path(__file__).with_name("seed_dev.sql"),
                    "r",
                    encoding="utf-8",
                ) as seed:
                    conn.executescript(seed.read())
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    if APP_ENV == "production":
        print("Esquema de producción inicializado sin cuentas demo.")
    else:
        print("Esquema inicializado; se añadieron datos demo solo si estaba vacío.")