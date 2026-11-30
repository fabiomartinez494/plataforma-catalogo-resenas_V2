import hashlib
import logging
import math
import os
import secrets
import smtplib
import ssl
import sqlite3
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path
from functools import wraps
from urllib.parse import urlparse
from uuid import uuid4

from dotenv import load_dotenv
from flask import (
    Flask,
    jsonify,
    render_template,
    request,
    redirect,
    url_for,
    session,
    abort,
    flash,
)
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect
from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix

from catalog_sources import CatalogSourceError, search_provider, upsert_catalog_records
from database import get_connection

load_dotenv()

APP_ENV = os.environ.get("APP_ENV", "development").strip().lower()
if APP_ENV not in {"development", "production", "testing"}:
    raise RuntimeError("APP_ENV debe ser development, testing o production.")

SECRET_KEY = os.environ.get("SECRET_KEY")
if APP_ENV == "production" and (not SECRET_KEY or len(SECRET_KEY) < 32):
    raise RuntimeError(
        "En producción, configura SECRET_KEY con al menos 32 caracteres aleatorios."
    )

PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_FROM = os.environ.get("SMTP_FROM", "").strip()
SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "").strip()
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_SECURITY = os.environ.get("SMTP_SECURITY", "starttls").strip().lower()
if SMTP_SECURITY not in {"starttls", "ssl"}:
    raise RuntimeError("SMTP_SECURITY debe ser starttls o ssl.")
if APP_ENV == "production":
    missing_mail_settings = [
        name
        for name, value in (
            ("PUBLIC_BASE_URL", PUBLIC_BASE_URL),
            ("SMTP_HOST", SMTP_HOST),
            ("SMTP_FROM", SMTP_FROM),
            ("SMTP_USERNAME", SMTP_USERNAME),
            ("SMTP_PASSWORD", SMTP_PASSWORD),
        )
        if not value
    ]
    if missing_mail_settings:
        raise RuntimeError(
            "Faltan variables de producción: "
            + ", ".join(missing_mail_settings)
            + "."
        )
    if urlparse(PUBLIC_BASE_URL).scheme != "https" or not urlparse(PUBLIC_BASE_URL).netloc:
        raise RuntimeError("PUBLIC_BASE_URL debe ser una URL HTTPS pública.")

app = Flask(__name__)
app.config.update(
    SECRET_KEY=SECRET_KEY or "clave_secreta_desarrollo_hu04",
    APP_ENV=APP_ENV,
    DEBUG=APP_ENV == "development",
    MAX_CONTENT_LENGTH=3 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=APP_ENV == "production",
    WTF_CSRF_ENABLED=True,
    WTF_CSRF_TIME_LIMIT=3600,
    WTF_CSRF_SSL_STRICT=APP_ENV == "production",
)
limiter = Limiter(
    get_remote_address,
    app=app,
    storage_uri=os.environ.get("RATELIMIT_STORAGE_URI", "memory://"),
)
try:
    trusted_proxy_count = int(os.environ.get("TRUSTED_PROXY_COUNT", "0"))
except ValueError as error:
    raise RuntimeError("TRUSTED_PROXY_COUNT debe ser un entero entre 0 y 5.") from error
if not 0 <= trusted_proxy_count <= 5:
    raise RuntimeError("TRUSTED_PROXY_COUNT debe ser un entero entre 0 y 5.")
if trusted_proxy_count:
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=trusted_proxy_count,
        x_proto=trusted_proxy_count,
    )
csrf = CSRFProtect(app)
_AVATAR_UPLOAD_DIR = Path(app.root_path) / "static" / "uploads" / "avatars"
_AVATAR_MAX_BYTES = 2 * 1024 * 1024
_AVATAR_MAX_PIXELS = 20_000_000
_AVATAR_ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
_ACCOUNT_TOKEN_LIFETIME_HOURS = {
    "verificacion": 24,
    "recuperacion": 1,
}


def _create_account_token(conn, id_usuario, tipo):
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    expires_at = (
        datetime.now(timezone.utc)
        + timedelta(hours=_ACCOUNT_TOKEN_LIFETIME_HOURS[tipo])
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("DELETE FROM account_tokens WHERE vence_en <= ?", (now,))
    conn.execute(
        "DELETE FROM account_tokens WHERE id_usuario = ? AND tipo = ?",
        (id_usuario, tipo),
    )
    conn.execute(
        """
        INSERT INTO account_tokens (id_usuario, tipo, token_hash, vence_en)
        VALUES (?, ?, ?, ?)
        """,
        (
            id_usuario,
            tipo,
            hashlib.sha256(token.encode("utf-8")).hexdigest(),
            expires_at,
        ),
    )
    return token


def _find_account_token(conn, token, tipo):
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return conn.execute(
        """
        SELECT id_token, id_usuario
        FROM account_tokens
        WHERE token_hash = ? AND tipo = ? AND vence_en > ?
        """,
        (token_hash, tipo, now),
    ).fetchone()


def _parse_geographic_bounds(args):
    names = ("west", "south", "east", "north")
    values = [args.get(name, "").strip() for name in names]
    if not any(values):
        return None
    if any(not value for value in values):
        raise ValueError("Se requieren los cuatro límites geográficos.")
    try:
        bounds = tuple(float(value) for value in values)
    except ValueError as error:
        raise ValueError("Los límites geográficos deben ser números.") from error
    west, south, east, north = bounds
    if (
        not all(math.isfinite(value) for value in bounds)
        or not (-180 <= west < east <= 180)
        or not (-90 <= south < north <= 90)
    ):
        raise ValueError("Los límites geográficos están fuera de rango.")
    return bounds


def _consume_account_token(conn, token, tipo):
    conn.execute("BEGIN IMMEDIATE")
    token_row = _find_account_token(conn, token, tipo)
    if token_row is None:
        conn.rollback()
        return None

    deleted = conn.execute(
        "DELETE FROM account_tokens WHERE id_token = ?",
        (token_row["id_token"],),
    ).rowcount
    if deleted != 1:
        conn.rollback()
        return None
    return token_row


def _deliver_account_email(recipient, subject, body):
    if not SMTP_HOST:
        if APP_ENV == "development":
            app.logger.warning(
                "SMTP no configurado; correo de desarrollo para %s:\n%s",
                recipient,
                body,
            )
            return False
        raise RuntimeError("El envío de correo no está configurado.")

    message = EmailMessage()
    message["From"] = SMTP_FROM
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    context = ssl.create_default_context()

    if SMTP_SECURITY == "ssl":
        server = smtplib.SMTP_SSL(
            SMTP_HOST, SMTP_PORT, timeout=20, context=context
        )
    else:
        server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20)

    with server:
        if SMTP_SECURITY == "starttls":
            server.starttls(context=context)
        server.login(SMTP_USERNAME, SMTP_PASSWORD)
        server.send_message(message)
    return True


def _account_link(endpoint, token):
    path = url_for(endpoint, token=token)
    return f"{PUBLIC_BASE_URL}{path}" if PUBLIC_BASE_URL else url_for(
        endpoint, token=token, _external=True
    )


def _send_account_link(recipient, purpose, endpoint, token):
    link = _account_link(endpoint, token)
    body = (
        f"Usa este enlace para {purpose}. Expira pronto y solo se puede usar una vez:\n\n"
        f"{link}\n"
    )
    try:
        return _deliver_account_email(recipient, "Catálogo: " + purpose, body)
    except (OSError, smtplib.SMTPException) as error:
        app.logger.error(
            "No se pudo enviar el correo de %s: %s",
            purpose,
            error,
        )
        return False


def es_url_segura(destino):
    if not destino:
        return False
    partes = urlparse(destino)
    return (
        partes.scheme == ""
        and partes.netloc == ""
        and destino.startswith("/")
        and not destino.startswith(("//", "/\\"))
    )


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "id_usuario" not in session:
            if request.method == "GET":
                siguiente = request.path
            elif "id_item" in kwargs:
                siguiente = url_for("detalle_item", id_item=kwargs["id_item"])
            else:
                siguiente = url_for("catalogo")
            flash("Debes iniciar sesión para acceder a esta función.", "error")
            return redirect(url_for("login", next=siguiente))
        return f(*args, **kwargs)
    return decorated_function


def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "id_usuario" not in session or session.get("rol") != "admin":
            abort(403)
        return f(*args, **kwargs)
    return decorated_function


def development_only(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if APP_ENV == "production":
            abort(404)
        return f(*args, **kwargs)
    return decorated_function


@app.route("/registro", methods=["GET", "POST"])
@limiter.limit("5 per hour", methods=["POST"])
def registro():
    if "id_usuario" in session:
        return redirect(url_for("catalogo"))

    if request.method == "POST":
        nombre = request.form.get("nombre", "").strip()
        correo = request.form.get("correo", "").strip().lower()
        contrasena = request.form.get("contrasena", "")
        confirmar = request.form.get("confirmar_contrasena", "")

        error = None
        if not nombre or not correo or not contrasena:
            error = "Todos los campos son obligatorios."
        elif "@" not in correo or "." not in correo.split("@")[-1]:
            error = "Ingresa un correo electrónico válido."
        elif len(contrasena) < 12:
            error = "La contraseña debe tener al menos 12 caracteres."
        elif len(contrasena) > 128:
            error = "La contraseña no puede superar los 128 caracteres."
        elif contrasena != confirmar:
            error = "Las contraseñas no coinciden."

        if error:
            return render_template(
                "registro.html", error=error, nombre=nombre, correo=correo
            )

        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id_usuario FROM usuarios WHERE LOWER(correo) = ?",
                (correo,),
            )
            if cursor.fetchone():
                return render_template(
                    "registro.html",
                    error="Ese correo ya está registrado.",
                    nombre=nombre,
                    correo=correo,
                )

            try:
                cursor.execute(
                    """
                    INSERT INTO usuarios (
                        nombre, correo, contrasena, rol, email_verificado
                    )
                    VALUES (?, ?, ?, 'usuario', 0)
                    """,
                    (nombre, correo, generate_password_hash(contrasena)),
                )
                user_id = cursor.lastrowid
                verification_token = _create_account_token(
                    conn, user_id, "verificacion"
                )
                conn.commit()
            except sqlite3.IntegrityError:
                conn.rollback()
                cursor.execute(
                    "SELECT id_usuario FROM usuarios WHERE LOWER(correo) = ?",
                    (correo,),
                )
                if cursor.fetchone():
                    return render_template(
                        "registro.html",
                        error="Ese correo ya está registrado.",
                        nombre=nombre,
                        correo=correo,
                    )
                raise
        finally:
            conn.close()

        sent = _send_account_link(
            correo,
            "verificar tu correo",
            "verificar_email",
            verification_token,
        )
        if sent:
            flash(
                "Cuenta creada. Revisa tu correo para verificarla antes de iniciar sesión.",
                "exito",
            )
        elif APP_ENV == "development" and not SMTP_HOST:
            flash(
                "Cuenta creada. El enlace de verificación quedó en la consola del servidor.",
                "error",
            )
        else:
            flash(
                "La cuenta se creó, pero no se pudo enviar el correo. "
                "Solicita otro enlace de verificación.",
                "error",
            )
        return redirect(url_for("login"))

    return render_template("registro.html", error=None, nombre="", correo="")


@app.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if "id_usuario" in session:
        return redirect(url_for("catalogo"))

    siguiente = request.args.get("next") or request.form.get("next") or ""

    if request.method == "POST":
        correo = request.form.get("correo", "").strip().lower()
        contrasena = request.form.get("contrasena", "")
        if len(contrasena) > 128:
            return render_template(
                "login.html",
                error="Correo o contraseña incorrectos.",
                correo=correo,
                next=siguiente,
            )

        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id_usuario, nombre, contrasena, rol, foto_perfil, "
                "email_verificado "
                "FROM usuarios WHERE LOWER(correo) = ?",
                (correo,),
            )
            usuario = cursor.fetchone()
        finally:
            conn.close()

        if (
            usuario is None
            or not usuario["contrasena"]
            or not check_password_hash(usuario["contrasena"], contrasena)
        ):
            return render_template(
                "login.html",
                error="Correo o contraseña incorrectos.",
                correo=correo,
                next=siguiente,
            )

        if not usuario["email_verificado"]:
            return render_template(
                "login.html",
                error="Confirma tu correo para activar la cuenta.",
                correo=correo,
                next=siguiente,
                email_no_verificado=True,
            )

        session.clear()
        session["id_usuario"] = usuario["id_usuario"]
        session["nombre_usuario"] = usuario["nombre"]
        session["rol"] = usuario["rol"]
        session["foto_perfil"] = usuario["foto_perfil"]

        if es_url_segura(siguiente):
            return redirect(siguiente)
        return redirect(url_for("catalogo"))

    return render_template(
        "login.html",
        error=None,
        correo="",
        next=siguiente,
        email_no_verificado=False,
    )


@app.route("/cuenta/verificar/<token>", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def verificar_email(token):
    error = None
    conn = get_connection()
    try:
        token_row = _find_account_token(conn, token, "verificacion")
        if token_row is None:
            error = "El enlace de verificación no existe o ya expiró."
        elif request.method == "POST":
            token_row = _consume_account_token(conn, token, "verificacion")
            if token_row is None:
                error = "El enlace de verificación no existe o ya expiró."
                return render_template(
                    "verificar_email.html", token=token, error=error
                )
            conn.execute(
                "UPDATE usuarios SET email_verificado = 1 WHERE id_usuario = ?",
                (token_row["id_usuario"],),
            )
            conn.commit()
    finally:
        conn.close()

    if error is None and request.method == "POST":
        flash("Correo verificado. Ya puedes iniciar sesión.", "exito")
        return redirect(url_for("login"))
    return render_template(
        "verificar_email.html", token=token, error=error
    )


@app.route("/cuenta/reenviar-verificacion", methods=["GET", "POST"])
@limiter.limit("5 per hour", methods=["POST"])
def reenviar_verificacion():
    correo = ""
    mensaje = None
    if request.method == "POST":
        correo = request.form.get("correo", "").strip().lower()
        conn = get_connection()
        try:
            usuario = conn.execute(
                """
                SELECT id_usuario FROM usuarios
                WHERE LOWER(correo) = ? AND email_verificado = 0
                """,
                (correo,),
            ).fetchone()
            token = None
            if usuario is not None:
                token = _create_account_token(
                    conn, usuario["id_usuario"], "verificacion"
                )
                conn.commit()
        finally:
            conn.close()

        if token:
            _send_account_link(
                correo,
                "verificar tu correo",
                "verificar_email",
                token,
            )
        mensaje = (
            "Si existe una cuenta pendiente con ese correo, enviaremos "
            "un nuevo enlace de verificación."
        )
        if APP_ENV == "development" and not SMTP_HOST:
            mensaje += " En desarrollo, revisa la consola del servidor."

    return render_template(
        "solicitar_enlace.html",
        titulo="Reenviar verificación",
        descripcion="Ingresa el correo usado al crear la cuenta.",
        boton="Enviar enlace",
        correo=correo,
        mensaje=mensaje,
    )


@app.route("/cuenta/recuperar", methods=["GET", "POST"])
@limiter.limit("5 per hour", methods=["POST"])
def solicitar_recuperacion():
    correo = ""
    mensaje = None
    if request.method == "POST":
        correo = request.form.get("correo", "").strip().lower()
        conn = get_connection()
        try:
            usuario = conn.execute(
                """
                SELECT id_usuario FROM usuarios
                WHERE LOWER(correo) = ? AND email_verificado = 1
                """,
                (correo,),
            ).fetchone()
            token = None
            if usuario is not None:
                token = _create_account_token(
                    conn, usuario["id_usuario"], "recuperacion"
                )
                conn.commit()
        finally:
            conn.close()

        if token:
            _send_account_link(
                correo,
                "restablecer tu contraseña",
                "restablecer_contrasena",
                token,
            )
        mensaje = (
            "Si existe una cuenta verificada con ese correo, enviaremos "
            "un enlace para restablecer la contraseña."
        )
        if APP_ENV == "development" and not SMTP_HOST:
            mensaje += " En desarrollo, revisa la consola del servidor."

    return render_template(
        "solicitar_enlace.html",
        titulo="Recuperar contraseña",
        descripcion="Ingresa el correo de tu cuenta para recibir un enlace seguro.",
        boton="Solicitar recuperación",
        correo=correo,
        mensaje=mensaje,
    )


@app.route("/cuenta/restablecer/<token>", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def restablecer_contrasena(token):
    error = None
    conn = get_connection()
    try:
        token_row = _find_account_token(conn, token, "recuperacion")
        if token_row is None:
            error = "El enlace de recuperación no existe o ya expiró."
        elif request.method == "POST":
            nueva = request.form.get("contrasena_nueva", "")
            confirmar = request.form.get("confirmar_contrasena", "")
            if len(nueva) < 12:
                error = "La contraseña debe tener al menos 12 caracteres."
            elif len(nueva) > 128:
                error = "La contraseña no puede superar los 128 caracteres."
            elif nueva != confirmar:
                error = "Las contraseñas no coinciden."
            else:
                token_row = _consume_account_token(conn, token, "recuperacion")
                if token_row is None:
                    error = "El enlace de recuperación no existe o ya expiró."
                else:
                    conn.execute(
                        "UPDATE usuarios SET contrasena = ? WHERE id_usuario = ?",
                        (generate_password_hash(nueva), token_row["id_usuario"]),
                    )
                    conn.execute(
                        "DELETE FROM account_tokens WHERE id_usuario = ?",
                        (token_row["id_usuario"],),
                    )
                    conn.commit()
    finally:
        conn.close()

    if error is None and request.method == "POST":
        flash("Contraseña restablecida. Ya puedes iniciar sesión.", "exito")
        return redirect(url_for("login"))
    return render_template(
        "restablecer_contrasena.html", token=token, error=error
    )


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("catalogo"))


@app.route("/cuenta/seguridad", methods=["GET", "POST"])
@login_required
def seguridad_cuenta():
    error = None
    if request.method == "POST":
        actual = request.form.get("contrasena_actual", "")
        nueva = request.form.get("contrasena_nueva", "")
        confirmar = request.form.get("confirmar_contrasena", "")

        conn = get_connection()
        try:
            usuario = conn.execute(
                "SELECT contrasena FROM usuarios WHERE id_usuario = ?",
                (session["id_usuario"],),
            ).fetchone()
            if usuario is None:
                abort(404)

            if not usuario["contrasena"] or not check_password_hash(
                usuario["contrasena"], actual
            ):
                error = "La contraseña actual no es correcta."
            elif len(nueva) < 12:
                error = "La nueva contraseña debe tener al menos 12 caracteres."
            elif len(nueva) > 128:
                error = "La nueva contraseña no puede superar los 128 caracteres."
            elif nueva != confirmar:
                error = "Las nuevas contraseñas no coinciden."
            else:
                conn.execute(
                    "UPDATE usuarios SET contrasena = ? WHERE id_usuario = ?",
                    (
                        generate_password_hash(nueva),
                        session["id_usuario"],
                    ),
                )
                conn.execute(
                    "DELETE FROM account_tokens WHERE id_usuario = ?",
                    (session["id_usuario"],),
                )
                conn.commit()
        finally:
            conn.close()

        if error is None:
            flash("Contraseña actualizada correctamente.", "exito")
            return redirect(url_for("seguridad_cuenta"))

    return render_template("seguridad.html", error=error)


@app.route("/cuenta/eliminar", methods=["GET", "POST"])
@login_required
def eliminar_cuenta():
    error = None
    if request.method == "POST":
        password = request.form.get("contrasena_actual", "")
        user_id = session["id_usuario"]
        conn = get_connection()
        try:
            user = conn.execute(
                "SELECT contrasena, foto_perfil FROM usuarios WHERE id_usuario = ?",
                (user_id,),
            ).fetchone()
            if user is None:
                abort(404)
            if not user["contrasena"] or not check_password_hash(
                user["contrasena"], password
            ):
                error = "La contraseña actual no es correcta."
            else:
                old_photo = user["foto_perfil"]
                conn.execute("DELETE FROM favoritos WHERE id_usuario = ?", (user_id,))
                conn.execute("DELETE FROM account_tokens WHERE id_usuario = ?", (user_id,))
                conn.execute(
                    """
                    UPDATE usuarios
                    SET nombre = 'Usuario eliminado',
                        correo = ?,
                        contrasena = ?,
                        foto_perfil = NULL,
                        email_verificado = 0,
                        rol = 'usuario'
                    WHERE id_usuario = ?
                    """,
                    (
                        f"eliminado+{user_id}@cuenta.invalid",
                        generate_password_hash(secrets.token_urlsafe(48)),
                        user_id,
                    ),
                )
                conn.commit()
        finally:
            conn.close()

        if error is None:
            if old_photo and old_photo.startswith("/static/uploads/avatars/"):
                old_avatar = (Path(app.root_path) / old_photo.lstrip("/")).resolve()
                if old_avatar.parent == _AVATAR_UPLOAD_DIR.resolve() and old_avatar.is_file():
                    try:
                        old_avatar.unlink()
                    except OSError as file_error:
                        app.logger.warning(
                            "No se pudo borrar el avatar de una cuenta eliminada: %s",
                            file_error,
                        )
            session.clear()
            flash(
                "La cuenta fue eliminada. Tus reseñas quedaron anonimizadas y "
                "se borraron tus favoritos.",
                "exito",
            )
            return redirect(url_for("catalogo"))

    return render_template("eliminar_cuenta.html", error=error)


@app.route("/perfil/foto", methods=["POST"])
@login_required
@limiter.limit("10 per hour", methods=["POST"])
def actualizar_foto_perfil():
    foto = request.files.get("foto")
    if foto is None or not foto.filename:
        flash("Selecciona una imagen para tu perfil.", "error")
        return redirect(request.referrer or url_for("catalogo"))

    contenido = foto.stream.read(_AVATAR_MAX_BYTES + 1)
    if len(contenido) > _AVATAR_MAX_BYTES:
        flash("La imagen debe pesar 2 MB o menos.", "error")
        return redirect(request.referrer or url_for("catalogo"))

    try:
        with Image.open(BytesIO(contenido)) as image:
            if image.format not in _AVATAR_ALLOWED_FORMATS:
                raise ValueError("Formato no permitido.")
            if image.width * image.height > _AVATAR_MAX_PIXELS:
                raise ValueError("La imagen tiene demasiados píxeles.")
            image.verify()

        with Image.open(BytesIO(contenido)) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((512, 512))
            if image.mode in ("RGBA", "LA"):
                image = image.convert("RGBA")
                fondo = Image.new("RGB", image.size, "white")
                fondo.paste(image, mask=image.getchannel("A"))
                image = fondo
            else:
                image = image.convert("RGB")
            salida = BytesIO()
            image.save(salida, format="WEBP", quality=86, method=6)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError):
        flash(
            "No pude procesar esa imagen. Usa un archivo JPG, PNG o WebP válido.",
            "error",
        )
        return redirect(request.referrer or url_for("catalogo"))

    _AVATAR_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    nuevo_archivo = _AVATAR_UPLOAD_DIR / f"{uuid4().hex}.webp"
    nuevo_archivo.write_bytes(salida.getvalue())
    nueva_ruta = f"/static/uploads/avatars/{nuevo_archivo.name}"

    conn = get_connection()
    try:
        usuario = conn.execute(
            "SELECT foto_perfil FROM usuarios WHERE id_usuario = ?",
            (session["id_usuario"],),
        ).fetchone()
        if usuario is None:
            nuevo_archivo.unlink()
            abort(404)
        foto_anterior = usuario["foto_perfil"]
        conn.execute(
            "UPDATE usuarios SET foto_perfil = ? WHERE id_usuario = ?",
            (nueva_ruta, session["id_usuario"]),
        )
        conn.commit()
    except sqlite3.Error:
        if nuevo_archivo.is_file():
            nuevo_archivo.unlink()
        raise
    finally:
        conn.close()

    session["foto_perfil"] = nueva_ruta
    if foto_anterior and foto_anterior.startswith("/static/uploads/avatars/"):
        archivo_anterior = (Path(app.root_path) / foto_anterior.lstrip("/")).resolve()
        if archivo_anterior.parent == _AVATAR_UPLOAD_DIR.resolve() and archivo_anterior.is_file():
            try:
                archivo_anterior.unlink()
            except OSError as error:
                app.logger.warning("No se pudo borrar el avatar anterior: %s", error)

    flash("Foto de perfil actualizada.", "exito")
    return redirect(request.referrer or url_for("catalogo"))


# Rutas de demostración locales; se conservan para las pruebas existentes.
@app.route("/simular-login")
@development_only
def simular_login():
    session["id_usuario"] = 1
    session["nombre_usuario"] = "Fabio"
    session["rol"] = "usuario"
    return redirect(request.referrer or url_for("catalogo"))


@app.route("/simular-admin")
@development_only
def simular_admin():
    session["id_usuario"] = 4
    session["nombre_usuario"] = "Admin"
    session["rol"] = "admin"
    return redirect(request.referrer or url_for("catalogo"))


@app.route("/simular-logout")
@development_only
def simular_logout():
    session.clear()
    return redirect(request.referrer or url_for("catalogo"))

@app.route("/")
@app.route("/catalogo")
def catalogo():
    busqueda = request.args.get("q", "").strip()
    categoria_sel = request.args.get("categoria", "").strip()
    try:
        geo_bounds = _parse_geographic_bounds(request.args)
    except ValueError:
        abort(400)
    if geo_bounds is not None and categoria_sel != "Locales":
        abort(400)
    try:
        page = max(int(request.args.get("page", "1")), 1)
    except ValueError:
        page = 1
    page_size = 24
    section_page_size = 8
    geo_query = (
        dict(zip(("west", "south", "east", "north"), geo_bounds))
        if geo_bounds is not None
        else {}
    )
    featured_items = []
    favoritos_ids = set()

    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT DISTINCT categoria FROM items
            WHERE categoria IS NOT NULL AND categoria != ''
            ORDER BY categoria ASC
            """
        )
        categorias_disponibles = {
            fila["categoria"] for fila in cursor.fetchall()
        }
        categorias_principales = ["Videojuegos", "Películas", "Locales"]
        categorias = categorias_principales + sorted(
            categorias_disponibles - set(categorias_principales)
        )

        category_sections = []
        if not busqueda and not categoria_sel:
            items = []
            page = 1
            total_items = 0
            total_pages = 1
            cursor.execute(
                """
                WITH review_stats AS (
                    SELECT
                        id_item,
                        COUNT(*) AS total_resenas,
                        ROUND(AVG(calificacion), 1) AS promedio
                    FROM resenas
                    GROUP BY id_item
                ),
                favorite_stats AS (
                    SELECT id_item, COUNT(*) AS total_favoritos
                    FROM favoritos
                    GROUP BY id_item
                )
                SELECT
                    i.id_item,
                    i.titulo,
                    i.descripcion,
                    i.categoria,
                    i.imagen_url,
                    i.fuente,
                    i.ubicacion,
                    i.latitud,
                    i.longitud,
                    COALESCE(r.promedio, 0) AS promedio,
                    COALESCE(r.total_resenas, 0) AS total_resenas,
                    COALESCE(f.total_favoritos, 0) AS total_favoritos
                FROM items i
                LEFT JOIN review_stats r ON i.id_item = r.id_item
                LEFT JOIN favorite_stats f ON i.id_item = f.id_item
                WHERE i.activo = 1 AND i.archivado = 0
                  AND (COALESCE(r.total_resenas, 0) > 0
                       OR COALESCE(f.total_favoritos, 0) > 0)
                ORDER BY
                    COALESCE(f.total_favoritos, 0) DESC,
                    COALESCE(r.total_resenas, 0) DESC,
                    COALESCE(r.promedio, 0) DESC,
                    i.id_item ASC
                LIMIT 6
                """
            )
            featured_items = cursor.fetchall()

            for categoria in categorias:
                cursor.execute(
                    "SELECT COUNT(*) FROM items "
                    "WHERE activo = 1 AND archivado = 0 AND categoria = ?",
                    (categoria,),
                )
                category_total = cursor.fetchone()[0]
                if not category_total:
                    continue

                section_order = "i.titulo COLLATE NOCASE ASC, i.id_item ASC"
                if categoria == "Locales":
                    section_order = (
                        "CASE WHEN i.imagen_url LIKE "
                        "'https://commons.wikimedia.org/wiki/Special:FilePath/%' "
                        "THEN 0 ELSE 1 END, i.titulo COLLATE NOCASE ASC, i.id_item ASC"
                    )

                cursor.execute(
                    f"""
                    SELECT
                        i.id_item,
                        i.titulo,
                        i.descripcion,
                        i.categoria,
                        i.imagen_url,
                        i.fuente,
                        i.ubicacion,
                        i.latitud,
                        i.longitud,
                        COALESCE(ROUND(AVG(r.calificacion), 1), 0) AS promedio,
                        COUNT(r.id_resena) AS total_resenas
                    FROM items i
                    LEFT JOIN resenas r ON i.id_item = r.id_item
                    WHERE i.activo = 1 AND i.archivado = 0 AND i.categoria = ?
                    GROUP BY i.id_item
                    ORDER BY {section_order}
                    LIMIT ?
                    """,
                    (categoria, section_page_size),
                )
                category_sections.append(
                    {
                        "category": categoria,
                        "items": cursor.fetchall(),
                        "total_items": category_total,
                    }
                )
                total_items += category_total
        else:
            filtros = ["i.activo = 1", "i.archivado = 0"]
            params = []
            if busqueda:
                patron = f"%{busqueda}%"
                if categoria_sel == "Locales":
                    filtros.append(
                        "(i.titulo LIKE ? OR i.descripcion LIKE ? OR i.ubicacion LIKE ?)"
                    )
                    params.extend([patron, patron, patron])
                else:
                    filtros.append("(i.titulo LIKE ? OR i.descripcion LIKE ?)")
                    params.extend([patron, patron])
            if categoria_sel:
                filtros.append("i.categoria = ?")
                params.append(categoria_sel)
            if geo_bounds is not None:
                west, south, east, north = geo_bounds
                filtros.extend(
                    [
                        "i.longitud >= ?",
                        "i.latitud >= ?",
                        "i.longitud <= ?",
                        "i.latitud <= ?",
                    ]
                )
                params.extend([west, south, east, north])

            where_sql = " AND ".join(filtros)
            cursor.execute(
                f"SELECT COUNT(*) FROM items i WHERE {where_sql}",
                params,
            )
            total_items = cursor.fetchone()[0]
            total_pages = max((total_items + page_size - 1) // page_size, 1)
            page = min(page, total_pages)

            result_order = "i.id_item ASC"
            if categoria_sel == "Locales":
                result_order = (
                    "CASE WHEN i.imagen_url LIKE "
                    "'https://commons.wikimedia.org/wiki/Special:FilePath/%' "
                    "THEN 0 ELSE 1 END, i.id_item ASC"
                )

            query = f"""
                SELECT
                    i.id_item,
                    i.titulo,
                    i.descripcion,
                    i.categoria,
                    i.imagen_url,
                    i.fuente,
                    i.ubicacion,
                    i.latitud,
                    i.longitud,
                    COALESCE(ROUND(AVG(r.calificacion), 1), 0) AS promedio,
                    COUNT(r.id_resena) AS total_resenas
                FROM items i
                LEFT JOIN resenas r ON i.id_item = r.id_item
                WHERE {where_sql}
                GROUP BY i.id_item
                ORDER BY {result_order}
                LIMIT ? OFFSET ?
            """
            cursor.execute(query, params + [page_size, (page - 1) * page_size])
            items = cursor.fetchall()

        proveedor_por_categoria = {
            "Videojuegos": "igdb",
            "Películas": "tmdb",
        }
        source = proveedor_por_categoria.get(categoria_sel)
        if busqueda and source and not items and total_items == 0:
            try:
                records = search_provider(source, busqueda)
            except CatalogSourceError as error:
                flash(str(error), "error")
            else:
                item_ids = upsert_catalog_records(conn, categoria_sel, records)
                conn.commit()
                if item_ids:
                    total_items = len(set(item_ids))
                    total_pages = 1
                    placeholders = ",".join("?" for _ in item_ids)
                    cursor.execute(
                        f"""
                        SELECT
                            i.id_item,
                            i.titulo,
                            i.descripcion,
                            i.categoria,
                            i.imagen_url,
                            i.fuente,
                            i.ubicacion,
                            i.latitud,
                            i.longitud,
                            COALESCE(ROUND(AVG(r.calificacion), 1), 0) AS promedio,
                            COUNT(r.id_resena) AS total_resenas
                        FROM items i
                        LEFT JOIN resenas r ON i.id_item = r.id_item
                        WHERE i.activo = 1 AND i.archivado = 0
                          AND i.id_item IN ({placeholders})
                        GROUP BY i.id_item
                        ORDER BY i.id_item ASC
                        """,
                        item_ids,
                    )
                    items = cursor.fetchall()

        id_usuario = session.get("id_usuario")
        if id_usuario is not None:
            cursor.execute(
                "SELECT id_item FROM favoritos WHERE id_usuario = ?",
                (id_usuario,),
            )
            favoritos_ids = {row["id_item"] for row in cursor.fetchall()}
    finally:
        conn.close()

    return render_template(
        "catalogo.html",
        items=items,
        featured_items=featured_items,
        favoritos_ids=favoritos_ids,
        category_sections=category_sections,
        categorias=categorias,
        busqueda=busqueda,
        categoria_sel=categoria_sel,
        page=page,
        total_pages=total_pages,
        total_items=total_items,
        geo_bounds=geo_bounds,
        geo_query=geo_query,
    )


@app.route("/api/locales")
def api_locales():
    try:
        bounds = _parse_geographic_bounds(request.args)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    if bounds is None:
        return jsonify(error="Indica los límites del mapa."), 400

    query = request.args.get("q", "").strip()
    if len(query) > 100:
        return jsonify(error="La búsqueda no puede superar 100 caracteres."), 400

    west, south, east, north = bounds
    params = [west, south, east, north]
    query_filter = ""
    if query:
        query_filter = (
            "AND (titulo LIKE ? OR descripcion LIKE ? OR ubicacion LIKE ?)"
        )
        pattern = f"%{query}%"
        params.extend([pattern, pattern, pattern])
    conn = get_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT id_item, titulo, ubicacion, latitud, longitud
            FROM items
            WHERE activo = 1
              AND archivado = 0
              AND categoria = 'Locales'
              AND latitud IS NOT NULL
              AND longitud IS NOT NULL
              AND longitud >= ? AND latitud >= ?
              AND longitud <= ? AND latitud <= ?
              {query_filter}
            LIMIT 251
            """,
            params,
        ).fetchall()
    finally:
        conn.close()

    truncated = len(rows) > 250
    return jsonify(
        items=[
            {
                "id": row["id_item"],
                "title": row["titulo"],
                "location": row["ubicacion"],
                "latitude": row["latitud"],
                "longitude": row["longitud"],
                "url": url_for("detalle_item", id_item=row["id_item"]),
            }
            for row in rows[:250]
        ],
        truncated=truncated,
    )


# Vista de lectura (pública)
@app.route("/item/<int:id_item>", methods=["GET"])
def detalle_item(id_item):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM items WHERE id_item = ?", (id_item,))
    item = cursor.fetchone()

    if item is None or (
        (not item["activo"] or item["archivado"])
        and session.get("rol") != "admin"
    ):
        conn.close()
        return "Ítem no encontrado", 404

    # Hacemos JOIN con usuarios para obtener el nombre del autor desde su ID
    cursor.execute("""
        SELECT r.id_resena, r.id_usuario, u.nombre AS autor, r.calificacion, r.comentario, r.reportada, r.fecha
        FROM resenas r
        JOIN usuarios u ON r.id_usuario = u.id_usuario
        WHERE r.id_item = ?
        ORDER BY r.fecha DESC
    """, (id_item,))
    resenas = cursor.fetchall()

    es_favorito = False
    if "id_usuario" in session:
        cursor.execute("""
            SELECT 1 FROM favoritos
            WHERE id_usuario = ? AND id_item = ?
        """, (session["id_usuario"], id_item))
        es_favorito = cursor.fetchone() is not None

    conn.close()

    return render_template("detalle.html", item=item, resenas=resenas, es_favorito=es_favorito)

# Ruta protegida con @login_required exclusivamente para escribir y calificar (HU-04)
@app.route("/item/<int:id_item>/resenar", methods=["POST"])
@login_required
@limiter.limit("10 per hour", methods=["POST"])
def crear_resena(id_item):
    calificacion = int(request.form.get("calificacion", 5))
    comentario = request.form.get("comentario", "").strip()
    id_usuario = session["id_usuario"]

    if comentario and 1 <= calificacion <= 5:
        conn = get_connection()
        cursor = conn.cursor()
        item = cursor.execute(
            "SELECT id_item FROM items "
            "WHERE id_item = ? AND activo = 1 AND archivado = 0",
            (id_item,),
        ).fetchone()
        if item is None:
            conn.close()
            abort(404)
        cursor.execute(
            """
            INSERT INTO resenas (id_usuario, id_item, calificacion, comentario)
            VALUES (?, ?, ?, ?)
            """,
            (id_usuario, id_item, calificacion, comentario),
        )
        conn.commit()
        conn.close()

    return redirect(url_for("detalle_item", id_item=id_item))

# Ruta protegida para eliminar una reseña propia (HU-08) o moderar como admin (HU-10)
@app.route("/item/<int:id_item>/resena/<int:id_resena>/eliminar", methods=["POST"])
@login_required
def eliminar_resena(id_item, id_resena):
    id_usuario = session["id_usuario"]
    es_admin = session.get("rol") == "admin"

    conn = get_connection()
    cursor = conn.cursor()

    if es_admin:
        cursor.execute("""
            DELETE FROM resenas
            WHERE id_resena = ? AND id_item = ?
        """, (id_resena, id_item))
    else:
        cursor.execute("""
            DELETE FROM resenas
            WHERE id_resena = ? AND id_item = ? AND id_usuario = ?
        """, (id_resena, id_item, id_usuario))

    conn.commit()
    conn.close()
    return redirect(url_for("detalle_item", id_item=id_item))

# Ruta protegida para editar reseña propia (HU-07)
@app.route("/resena/<int:id_resena>/editar", methods=["GET", "POST"])
@login_required
def editar_resena(id_resena):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM resenas WHERE id_resena = ?", (id_resena,))
    resena = cursor.fetchone()

    # Si no existe o no pertenece al usuario actual, lo redirige
    if resena is None or resena["id_usuario"] != session["id_usuario"]:
        conn.close()
        return redirect(url_for("catalogo"))

    if request.method == "POST":
        calificacion = int(request.form.get("calificacion", 5))
        comentario = request.form.get("comentario", "").strip()

        if comentario and 1 <= calificacion <= 5:
            cursor.execute("""
                UPDATE resenas
                SET calificacion = ?, comentario = ?
                WHERE id_resena = ? AND id_usuario = ?
            """, (calificacion, comentario, id_resena, session["id_usuario"]))
            conn.commit()

        id_item = resena["id_item"]
        conn.close()
        return redirect(url_for("detalle_item", id_item=id_item))

    conn.close()
    return render_template("editar_resena.html", resena=resena)

# Ruta protegida con @admin_required para agregar nuevos ítems (HU-09)
@app.route("/items/nuevo", methods=["GET", "POST"])
@admin_required
def nuevo_item():
    if request.method == "POST":
        titulo = request.form.get("titulo", "").strip()
        descripcion = request.form.get("descripcion", "").strip()
        categoria = request.form.get("categoria", "").strip()
        imagen_url = request.form.get("imagen_url", "").strip() or "/static/img/default.jpg"

        if titulo and descripcion and categoria:
            conn = get_connection()
            conn.execute("""
                INSERT INTO items (titulo, descripcion, categoria, imagen_url)
                VALUES (?, ?, ?, ?)
            """, (titulo, descripcion, categoria, imagen_url))
            conn.commit()
            conn.close()
            return redirect(url_for("catalogo"))

    return render_template("nuevo_item.html")


@app.route("/admin/items-archivados")
@admin_required
def items_archivados():
    try:
        page = max(int(request.args.get("page", "1")), 1)
    except ValueError:
        page = 1
    page_size = 50
    conn = get_connection()
    try:
        total_items = conn.execute(
            "SELECT COUNT(*) FROM items WHERE archivado = 1"
        ).fetchone()[0]
        total_pages = max((total_items + page_size - 1) // page_size, 1)
        page = min(page, total_pages)
        items = conn.execute(
            """
            SELECT id_item, titulo, categoria, fuente, activo
            FROM items
            WHERE archivado = 1
            ORDER BY titulo COLLATE NOCASE, id_item
            LIMIT ? OFFSET ?
            """,
            (page_size, (page - 1) * page_size),
        ).fetchall()
    finally:
        conn.close()
    return render_template(
        "admin_archivados.html",
        items=items,
        page=page,
        total_pages=total_pages,
        total_items=total_items,
    )


@app.route("/items/<int:id_item>/archivar", methods=["POST"])
@admin_required
def archivar_item(id_item):
    conn = get_connection()
    try:
        cursor = conn.execute(
            "UPDATE items SET archivado = 1 WHERE id_item = ? AND archivado = 0",
            (id_item,),
        )
        if cursor.rowcount == 0:
            exists = conn.execute(
                "SELECT 1 FROM items WHERE id_item = ?", (id_item,)
            ).fetchone()
            if exists is None:
                abort(404)
        conn.commit()
    finally:
        conn.close()
    flash("Elemento archivado; sus reseñas y favoritos se conservaron.", "exito")
    return redirect(url_for("items_archivados"))


@app.route("/items/<int:id_item>/restaurar", methods=["POST"])
@admin_required
def restaurar_item(id_item):
    conn = get_connection()
    restored = False
    active = False
    try:
        cursor = conn.execute(
            "UPDATE items SET archivado = 0 WHERE id_item = ? AND archivado = 1",
            (id_item,),
        )
        restored = cursor.rowcount == 1
        state = conn.execute(
            "SELECT activo FROM items WHERE id_item = ?", (id_item,)
        ).fetchone()
        if state is None:
            abort(404)
        active = bool(state["activo"])
        conn.commit()
    finally:
        conn.close()
    if restored and active:
        flash("Elemento restaurado al catálogo.", "exito")
    elif restored:
        flash(
            "Se quitó el archivado, pero el elemento sigue inactivo en su fuente.",
            "error",
        )
    else:
        flash("El elemento ya no estaba archivado.", "exito")
    return redirect(url_for("items_archivados"))


# Ruta protegida para reportar una reseña ajena (HU-15)
@app.route("/item/<int:id_item>/resena/<int:id_resena>/reportar", methods=["POST"])
@login_required
def reportar_resena(id_item, id_resena):
    id_usuario = session["id_usuario"]
    conn = get_connection()
    conn.execute("""
        UPDATE resenas
        SET reportada = 1
        WHERE id_resena = ? AND id_item = ? AND id_usuario != ?
    """, (id_resena, id_item, id_usuario))
    conn.commit()
    conn.close()
    return redirect(url_for("detalle_item", id_item=id_item))

# Ruta protegida para que el admin desestime un reporte sin borrar la reseña (HU-15)
@app.route("/item/<int:id_item>/resena/<int:id_resena>/descartar-reporte", methods=["POST"])
@admin_required
def descartar_reporte(id_item, id_resena):
    conn = get_connection()
    conn.execute("""
        UPDATE resenas
        SET reportada = 0
        WHERE id_resena = ? AND id_item = ?
    """, (id_resena, id_item))
    conn.commit()
    conn.close()
    return redirect(url_for("detalle_item", id_item=id_item))

# Ruta protegida con @login_required para el perfil del usuario (HU-13)
@app.route("/perfil/")
@login_required
def perfil():
    id_usuario = session["id_usuario"]
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id_usuario, nombre, correo, rol, foto_perfil
        FROM usuarios
        WHERE id_usuario = ?
    """, (id_usuario,))
    usuario = cursor.fetchone()

    cursor.execute("""
        SELECT 
            r.id_resena,
            r.id_item,
            i.titulo AS item_titulo,
            i.categoria AS item_categoria,
            r.calificacion,
            r.comentario,
            r.fecha
        FROM resenas r
        JOIN items i ON r.id_item = i.id_item
        WHERE r.id_usuario = ?
        ORDER BY r.fecha DESC
    """, (id_usuario,))
    mis_resenas = cursor.fetchall()

    cursor.execute("""
        SELECT i.id_item, i.titulo, i.categoria, i.descripcion, f.fecha
        FROM favoritos f
        JOIN items i ON f.id_item = i.id_item
        WHERE f.id_usuario = ?
        ORDER BY f.fecha DESC
    """, (id_usuario,))
    mis_favoritos = cursor.fetchall()
    conn.close()

    return render_template("perfil.html", usuario=usuario, mis_resenas=mis_resenas, mis_favoritos=mis_favoritos)

# Ruta protegida con @login_required para alternar favoritos (HU-14)
@app.route("/item/<int:id_item>/favorito", methods=["POST"])
@login_required
def toggle_favorito(id_item):
    id_usuario = session["id_usuario"]
    conn = get_connection()
    cursor = conn.cursor()

    item = cursor.execute(
        "SELECT id_item FROM items "
        "WHERE id_item = ? AND activo = 1 AND archivado = 0",
        (id_item,),
    ).fetchone()
    if item is None:
        conn.close()
        abort(404)

    cursor.execute("""
        SELECT id_favorito FROM favoritos
        WHERE id_usuario = ? AND id_item = ?
    """, (id_usuario, id_item))
    existente = cursor.fetchone()

    if existente:
        cursor.execute("""
            DELETE FROM favoritos
            WHERE id_usuario = ? AND id_item = ?
        """, (id_usuario, id_item))
    else:
        cursor.execute("""
            INSERT INTO favoritos (id_usuario, id_item)
            VALUES (?, ?)
        """, (id_usuario, id_item))

    conn.commit()
    conn.close()
    return redirect(request.referrer or url_for("detalle_item", id_item=id_item))

if __name__ == "__main__":
    print("\n--- RUTAS DE DESARROLLO (MODO PRUEBA) ---")
    print("Catálogo (Visitante): http://127.0.0.1:5000/catalogo")
    print("Simular Usuario:      http://127.0.0.1:5000/simular-login")
    print("Simular Admin:        http://127.0.0.1:5000/simular-admin")
    print("Cerrar Sesión:        http://127.0.0.1:5000/simular-logout")
    print("-----------------------------------------\n")
    if APP_ENV == "production":
        raise SystemExit(
            "No uses el servidor de desarrollo en producción; ejecuta run_production.py."
        )
    app.run(debug=APP_ENV == "development")

