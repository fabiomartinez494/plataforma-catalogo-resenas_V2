import argparse
import getpass

from werkzeug.security import generate_password_hash

from database import APP_ENV, get_connection, init_db


def main():
    parser = argparse.ArgumentParser(
        description="Crea o eleva una cuenta de administrador."
    )
    parser.add_argument("correo", help="Correo de la cuenta administradora")
    parser.add_argument("--nombre", default="Administrador")
    args = parser.parse_args()

    if APP_ENV != "production":
        raise SystemExit("Define APP_ENV=production antes de crear el admin público.")
    if "@" not in args.correo or not args.nombre.strip():
        raise SystemExit("Proporciona un correo y nombre válidos.")

    password = getpass.getpass("Contraseña nueva (mínimo 12 caracteres): ")
    confirmation = getpass.getpass("Confirma la contraseña: ")
    if not 12 <= len(password) <= 128:
        raise SystemExit("La contraseña debe tener entre 12 y 128 caracteres.")
    if password != confirmation:
        raise SystemExit("Las contraseñas no coinciden.")

    init_db()
    conn = get_connection()
    try:
        existing_user = conn.execute(
            "SELECT id_usuario FROM usuarios WHERE LOWER(correo) = LOWER(?)",
            (args.correo.strip(),),
        ).fetchone()
        if existing_user:
            conn.execute(
                """
                UPDATE usuarios
                SET rol = 'admin', contrasena = ?, email_verificado = 1
                WHERE id_usuario = ?
                """,
                (generate_password_hash(password), existing_user["id_usuario"]),
            )
        else:
            conn.execute(
                """
                INSERT INTO usuarios (nombre, correo, contrasena, rol, email_verificado)
                VALUES (?, ?, ?, 'admin', 1)
                """,
                (
                    args.nombre.strip(),
                    args.correo.strip().lower(),
                    generate_password_hash(password),
                ),
            )
        conn.commit()
    finally:
        conn.close()
    print(f"Cuenta administradora lista para {args.correo.strip().lower()}.")


if __name__ == "__main__":
    main()
