import os
import sqlite3
from functools import wraps
from urllib.parse import urlparse

from flask import Flask, render_template, request, redirect, url_for, session, abort, flash
from werkzeug.security import check_password_hash, generate_password_hash

from database import get_connection

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "clave_secreta_desarrollo_hu04")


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


@app.route("/registro", methods=["GET", "POST"])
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
        elif len(contrasena) < 6:
            error = "La contraseña debe tener al menos 6 caracteres."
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
                    "INSERT INTO usuarios (nombre, correo, contrasena, rol) "
                    "VALUES (?, ?, ?, 'usuario')",
                    (nombre, correo, generate_password_hash(contrasena)),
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

        flash("Cuenta creada correctamente. Ya puedes iniciar sesión.", "exito")
        return redirect(url_for("login"))

    return render_template("registro.html", error=None, nombre="", correo="")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "id_usuario" in session:
        return redirect(url_for("catalogo"))

    siguiente = request.args.get("next") or request.form.get("next") or ""

    if request.method == "POST":
        correo = request.form.get("correo", "").strip().lower()
        contrasena = request.form.get("contrasena", "")

        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id_usuario, nombre, contrasena, rol "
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

        session.clear()
        session["id_usuario"] = usuario["id_usuario"]
        session["nombre_usuario"] = usuario["nombre"]
        session["rol"] = usuario["rol"]

        if es_url_segura(siguiente):
            return redirect(siguiente)
        return redirect(url_for("catalogo"))

    return render_template("login.html", error=None, correo="", next=siguiente)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("catalogo"))


# Rutas de demostración locales; se conservan para las pruebas existentes.
@app.route("/simular-login")
def simular_login():
    session["id_usuario"] = 1
    session["nombre_usuario"] = "Fabio"
    session["rol"] = "usuario"
    return redirect(request.referrer or url_for("catalogo"))


@app.route("/simular-admin")
def simular_admin():
    session["id_usuario"] = 4
    session["nombre_usuario"] = "Admin"
    session["rol"] = "admin"
    return redirect(request.referrer or url_for("catalogo"))


@app.route("/simular-logout")
def simular_logout():
    session.clear()
    return redirect(request.referrer or url_for("catalogo"))

@app.route("/")
@app.route("/catalogo")
def catalogo():
    busqueda = request.args.get("q", "").strip()
    categoria_sel = request.args.get("categoria", "").strip()

    conn = get_connection()
    cursor = conn.cursor()

    # Obtener categorías únicas existentes para llenar el selector (HU-12)
    cursor.execute("SELECT DISTINCT categoria FROM items WHERE categoria IS NOT NULL AND categoria != '' ORDER BY categoria ASC")
    categorias = [fila["categoria"] for fila in cursor.fetchall()]

    # Construir consulta dinámica para búsqueda y filtro (HU-11 y HU-12)
    query = """
        SELECT 
            i.id_item, 
            i.titulo, 
            i.descripcion, 
            i.categoria, 
            i.imagen_url,
            COALESCE(ROUND(AVG(r.calificacion), 1), 0) AS promedio
        FROM items i
        LEFT JOIN resenas r ON i.id_item = r.id_item
        WHERE 1=1
    """
    params = []

    if busqueda:
        query += " AND (i.titulo LIKE ? OR i.descripcion LIKE ?)"
        patron = f"%{busqueda}%"
        params.extend([patron, patron])

    if categoria_sel:
        query += " AND i.categoria = ?"
        params.append(categoria_sel)

    query += " GROUP BY i.id_item ORDER BY i.id_item ASC"

    cursor.execute(query, params)
    items = cursor.fetchall()
    conn.close()

    return render_template(
        "catalogo.html",
        items=items,
        categorias=categorias,
        busqueda=busqueda,
        categoria_sel=categoria_sel
    )

# Vista de lectura (pública)
@app.route("/item/<int:id_item>", methods=["GET"])
def detalle_item(id_item):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM items WHERE id_item = ?", (id_item,))
    item = cursor.fetchone()

    if item is None:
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
def crear_resena(id_item):
    calificacion = int(request.form.get("calificacion", 5))
    comentario = request.form.get("comentario", "").strip()
    id_usuario = session["id_usuario"]

    if comentario and 1 <= calificacion <= 5:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO resenas (id_usuario, id_item, calificacion, comentario)
            VALUES (?, ?, ?, ?)
        """, (id_usuario, id_item, calificacion, comentario))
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
        SELECT id_usuario, nombre, correo, rol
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
    app.run(debug=True)

