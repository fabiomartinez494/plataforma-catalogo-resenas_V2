import sqlite3

_DEMO_PASSWORD_HASH = (
    "pbkdf2:sha256:1000000$HZXoyFq9sGcBofzr$"
    "9a123e6b44bdcb51d73aeac75e0032dccc25913e8579b7794ec2a556bb4d0afb"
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
        conn.execute(
            "UPDATE usuarios SET contrasena = ? "
            "WHERE correo IN (?, ?, ?, ?) AND contrasena IS NULL",
            (
                _DEMO_PASSWORD_HASH,
                "fabio@ejemplo.cl",
                "bryan@ejemplo.cl",
                "diego@ejemplo.cl",
                "admin@ejemplo.cl",
            ),
        )
        conn.commit()


def get_connection():
    conn = sqlite3.connect("catalogo.db")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    _ensure_password_column(conn)
    return conn

def init_db():
    conn = get_connection()
    try:
        with open("schema.sql", "r", encoding="utf-8") as archivo:
            conn.executescript(archivo.read())
        conn.commit()
    finally:
        conn.close()

if __name__ == "__main__":
    init_db()
    print("Listo: base de datos creada con los 3 registros.")