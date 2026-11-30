import re
from io import BytesIO
import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import app as catalog_app
from backup_catalog import create_backup
import database as catalog_database
from catalog_sources import CatalogRecord, CatalogSourceError
from database import (
    _disable_demo_passwords,
    _ensure_email_verification_column,
    _ensure_item_source_columns,
    _ensure_profile_photo_column,
)
from PIL import Image
from werkzeug.security import check_password_hash


class CatalogSearchTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "catalog-test.db"
        conn = sqlite3.connect(self.db_path)
        try:
            conn.executescript(
                Path("schema.sql").read_text(encoding="utf-8")
            )
            conn.executescript(
                Path("seed_dev.sql").read_text(encoding="utf-8")
            )
            conn.execute(
                "INSERT INTO favoritos (id_usuario, id_item) VALUES (1, 1)"
            )
            conn.commit()
        finally:
            conn.close()
        self.connection_patch = patch(
            "app.get_connection", side_effect=self._get_connection
        )
        self.connection_patch.start()
        catalog_app.app.config.update(
            TESTING=True,
            WTF_CSRF_ENABLED=False,
            RATELIMIT_ENABLED=False,
        )
        self.client = catalog_app.app.test_client()

    def tearDown(self):
        self.connection_patch.stop()
        self.temp_dir.cleanup()

    def _get_connection(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def test_api_search_saves_records_and_keeps_user_relations(self):
        record = CatalogRecord(
            source="tmdb",
            external_id="88001",
            title="Película encontrada",
            description="Descripción de prueba",
            image_url="/static/img/catalog-placeholder.svg",
        )
        with patch("app.search_provider", return_value=[record]) as search:
            response = self.client.get(
                "/catalogo?q=Pel%C3%ADcula+encontrada&categoria=Pel%C3%ADculas"
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Película encontrada", response.get_data(as_text=True))
        search.assert_called_once_with("tmdb", "Película encontrada")

        conn = self._get_connection()
        try:
            item = conn.execute(
                "SELECT id_item FROM items WHERE fuente = 'tmdb' AND id_externo = ?",
                ("88001",),
            ).fetchone()
            favorite = conn.execute(
                "SELECT id_item FROM favoritos WHERE id_usuario = 1"
            ).fetchone()
        finally:
            conn.close()
        self.assertIsNotNone(item)
        self.assertEqual(favorite["id_item"], 1)

        with patch("app.search_provider") as search:
            response = self.client.get(
                "/catalogo?q=Pel%C3%ADcula+encontrada&categoria=Pel%C3%ADculas"
            )
        self.assertEqual(response.status_code, 200)
        search.assert_not_called()

    def test_provider_configuration_error_is_shown(self):
        with patch(
            "app.search_provider",
            side_effect=CatalogSourceError("Falta configurar TMDB."),
        ):
            response = self.client.get(
                "/catalogo?q=No+existe&categoria=Pel%C3%ADculas"
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Falta configurar TMDB.", response.get_data(as_text=True))

    def test_catalog_paginates_large_local_result_sets(self):
        conn = self._get_connection()
        try:
            conn.executemany(
                """
                INSERT INTO items (titulo, descripcion, categoria, imagen_url)
                VALUES (?, '', 'Locales', '/static/img/catalog-placeholder.svg')
                """,
                [(f"Local añadido {index}",) for index in range(24)],
            )
            conn.commit()
        finally:
            conn.close()

        response = self.client.get("/catalogo?categoria=Locales&page=2")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("Página 2 de 2 (25 ítems)", html)
        self.assertIn("Local añadido 23", html)
        self.assertNotIn("La Bota", html)

    def test_map_endpoint_limits_markers_to_the_viewport_and_caps_payload(self):
        conn = self._get_connection()
        try:
            conn.executemany(
                """
                INSERT INTO items (
                    titulo, descripcion, categoria, imagen_url, latitud, longitud
                )
                VALUES (?, '', 'Locales', '/static/img/catalog-placeholder.svg', ?, ?)
                """,
                [
                    (f"Mapa {index:03}", -39.8, -73.2)
                    for index in range(251)
                ]
                + [("Fuera del mapa", -39.8, -75.0)],
            )
            conn.commit()
        finally:
            conn.close()

        response = self.client.get(
            "/api/locales?west=-74&south=-40&east=-73&north=-39"
        )
        payload = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(payload["items"]), 250)
        self.assertTrue(payload["truncated"])
        self.assertTrue(all(item["title"].startswith("Mapa ") for item in payload["items"]))

    def test_catalog_geographic_filter_limits_locale_results(self):
        conn = self._get_connection()
        try:
            conn.executemany(
                """
                INSERT INTO items (
                    titulo, descripcion, categoria, imagen_url, latitud, longitud
                )
                VALUES (?, '', 'Locales', '/static/img/catalog-placeholder.svg', ?, ?)
                """,
                [
                    ("Dentro del área", -39.8, -73.2),
                    ("Fuera del área", -39.8, -75.0),
                ],
            )
            conn.commit()
        finally:
            conn.close()

        response = self.client.get(
            "/catalogo?categoria=Locales&west=-74&south=-40&east=-73&north=-39"
        )
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("Dentro del área", html)
        self.assertNotIn("Fuera del área", html)
        self.assertIn("Filtrar catálogo por esta zona", html)

    def test_map_endpoint_rejects_invalid_or_missing_viewport(self):
        self.assertEqual(self.client.get("/api/locales").status_code, 400)
        self.assertEqual(
            self.client.get(
                "/api/locales?west=10&south=-40&east=-10&north=-39"
            ).status_code,
            400,
        )

    def test_homepage_groups_items_by_category_and_links_to_full_lists(self):
        conn = self._get_connection()
        try:
            conn.executemany(
                """
                INSERT INTO items (titulo, descripcion, categoria, imagen_url)
                VALUES (?, '', ?, '/static/img/catalog-placeholder.svg')
                """,
                [
                    ("Juego de prueba", "Videojuegos"),
                    ("Película de prueba", "Películas"),
                    ("Local de prueba", "Locales"),
                ],
            )
            conn.commit()
        finally:
            conn.close()

        response = self.client.get("/catalogo")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('<h2 id="category-1">Videojuegos</h2>', html)
        self.assertIn('<h2 id="category-2">Películas</h2>', html)
        self.assertIn('<h2 id="category-3">Locales</h2>', html)
        self.assertIn("Ver todos (2)", html)
        self.assertIn("Juego de prueba", html)
        self.assertIn("Película de prueba", html)
        self.assertIn("Local de prueba", html)

    def test_commons_image_shows_its_attribution_link(self):
        conn = self._get_connection()
        try:
            conn.execute(
                """
                INSERT INTO items (
                    titulo, descripcion, categoria, imagen_url, fuente, id_externo
                )
                VALUES (?, '', 'Locales', ?, 'osm', 'node/commons-test')
                """,
                (
                    "Café Centro",
                    "https://commons.wikimedia.org/wiki/Special:FilePath/"
                    "Caf%C3%A9%20Centro.jpg?width=800",
                ),
            )
            conn.commit()
        finally:
            conn.close()

        response = self.client.get("/catalogo?categoria=Locales")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("Imagen: Wikimedia Commons (autor y licencia)", html)
        self.assertIn(
            "https://commons.wikimedia.org/wiki/File:Caf%C3%A9%20Centro.jpg",
            html,
        )

    def test_featured_items_follow_community_relevance(self):
        response = self.client.get("/catalogo")
        html = response.get_data(as_text=True)
        featured = html.split('<section class="featured-section"', 1)[1].split(
            "</section>", 1
        )[0]

        self.assertIn("Destacados de la comunidad", featured)
        self.assertLess(featured.index("Elden Ring"), featured.index("La Bota"))
        self.assertLess(featured.index("La Bota"), featured.index("Resident Evil"))

    def test_logged_in_user_can_toggle_favorite_from_catalog_card(self):
        with self.client.session_transaction() as user_session:
            user_session["id_usuario"] = 1
            user_session["nombre_usuario"] = "Prueba"
            user_session["rol"] = "usuario"

        response = self.client.get("/catalogo")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('action="/item/1/favorito"', html)
        self.assertIn('aria-label="Quitar Elden Ring de favoritos"', html)
        self.assertIn('aria-pressed="true"', html)

    def test_settings_menu_exposes_theme_accessibility_preferences_and_security(self):
        response = self.client.get("/catalogo")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('id="open-settings"', html)
        self.assertIn("Modo oscuro", html)
        self.assertIn("Alto contraste", html)
        self.assertIn("Preferencias del catálogo", html)
        self.assertIn("Inicia sesión para gestionar tu cuenta", html)

    def test_csrf_protection_rejects_missing_tokens_and_accepts_valid_tokens(self):
        catalog_app.app.config["WTF_CSRF_ENABLED"] = True
        try:
            missing_token = self.client.post(
                "/login",
                data={"correo": "no-existe@example.test", "contrasena": "x"},
            )
            self.assertEqual(missing_token.status_code, 400)
            self.assertEqual(self.client.post("/logout").status_code, 400)

            login_page = self.client.get("/login")
            token_match = re.search(
                r'name="csrf_token" value="([^"]+)"',
                login_page.get_data(as_text=True),
            )
            self.assertIsNotNone(token_match)
            valid_token = self.client.post(
                "/login",
                data={
                    "csrf_token": token_match.group(1),
                    "correo": "no-existe@example.test",
                    "contrasena": "x",
                },
            )
            self.assertEqual(valid_token.status_code, 200)
            protected_logout = self.client.post(
                "/logout", data={"csrf_token": token_match.group(1)}
            )
            self.assertEqual(protected_logout.status_code, 302)
        finally:
            catalog_app.app.config["WTF_CSRF_ENABLED"] = False

    def test_demo_admin_route_is_hidden_in_production_mode(self):
        with patch("app.APP_ENV", "production"):
            response = self.client.get("/simular-admin")
        self.assertEqual(response.status_code, 404)

    def test_logout_requires_post_and_clears_session(self):
        with self.client.session_transaction() as user_session:
            user_session["id_usuario"] = 1
            user_session["nombre_usuario"] = "Fabio"
        self.assertEqual(self.client.get("/logout").status_code, 405)

        response = self.client.post("/logout")

        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as user_session:
            self.assertNotIn("id_usuario", user_session)

    def test_shared_preferences_assets_are_loaded_across_all_views(self):
        responses = [
            self.client.get("/catalogo"),
            self.client.get("/item/1"),
            self.client.get("/login"),
            self.client.get("/registro"),
        ]
        self.client.get("/simular-login")
        responses.extend(
            [
                self.client.get("/resena/1/editar"),
                self.client.get("/perfil/"),
                self.client.get("/cuenta/seguridad"),
            ]
        )
        self.client.get("/simular-admin")
        responses.append(self.client.get("/items/nuevo"))

        for response in responses:
            with self.subTest(path=response.request.path):
                html = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 200)
                self.assertIn("/static/css/preferences.css", html)
                self.assertIn("/static/js/preferences.js", html)

        for asset_path in (
            "/static/css/preferences.css",
            "/static/js/preferences.js",
        ):
            asset_response = self.client.get(asset_path)
            self.assertEqual(asset_response.status_code, 200)
            asset_response.close()

    def test_password_change_requires_current_password_and_updates_hash(self):
        with self.client.session_transaction() as user_session:
            user_session["id_usuario"] = 1
            user_session["nombre_usuario"] = "Fabio"
            user_session["rol"] = "usuario"

        response = self.client.post(
            "/cuenta/seguridad",
            data={
                "contrasena_actual": "123456",
                "contrasena_nueva": "nueva-clave-segura",
                "confirmar_contrasena": "nueva-clave-segura",
            },
            follow_redirects=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Contraseña actualizada correctamente.", response.get_data(as_text=True))
        conn = self._get_connection()
        try:
            password_hash = conn.execute(
                "SELECT contrasena FROM usuarios WHERE id_usuario = 1"
            ).fetchone()["contrasena"]
        finally:
            conn.close()
        self.assertTrue(check_password_hash(password_hash, "nueva-clave-segura"))

    def test_password_change_handles_user_without_a_password_hash(self):
        conn = self._get_connection()
        try:
            conn.execute(
                "UPDATE usuarios SET contrasena = '' WHERE id_usuario = 1"
            )
            conn.commit()
        finally:
            conn.close()
        with self.client.session_transaction() as user_session:
            user_session["id_usuario"] = 1
            user_session["nombre_usuario"] = "Fabio"
            user_session["rol"] = "usuario"

        response = self.client.post(
            "/cuenta/seguridad",
            data={
                "contrasena_actual": "123456",
                "contrasena_nueva": "nueva-clave-segura",
                "confirmar_contrasena": "nueva-clave-segura",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "La contraseña actual no es correcta.",
            response.get_data(as_text=True),
        )

    def test_registration_requires_email_verification_and_token_is_single_use(self):
        with patch.object(catalog_app, "_send_account_link", return_value=True) as send:
            response = self.client.post(
                "/registro",
                data={
                    "nombre": "Cuenta nueva",
                    "correo": "nueva@example.test",
                    "contrasena": "una-clave-muy-segura",
                    "confirmar_contrasena": "una-clave-muy-segura",
                },
            )

        self.assertEqual(response.status_code, 302)
        token = send.call_args.args[3]
        conn = self._get_connection()
        try:
            user = conn.execute(
                "SELECT id_usuario, email_verificado FROM usuarios "
                "WHERE correo = 'nueva@example.test'"
            ).fetchone()
        finally:
            conn.close()
        self.assertIsNotNone(user)
        self.assertEqual(user["email_verificado"], 0)
        user_id = user["id_usuario"]

        page = self.client.get(f"/cuenta/verificar/{token}")
        self.assertEqual(page.status_code, 200)
        verified = self.client.post(f"/cuenta/verificar/{token}")
        self.assertEqual(verified.status_code, 302)
        repeated = self.client.post(f"/cuenta/verificar/{token}")
        self.assertEqual(repeated.status_code, 200)
        self.assertIn("ya expiró", repeated.get_data(as_text=True))

        conn = self._get_connection()
        try:
            user = conn.execute(
                "SELECT email_verificado FROM usuarios WHERE id_usuario = ?",
                (user_id,),
            ).fetchone()
            tokens = conn.execute(
                "SELECT COUNT(*) AS count FROM account_tokens WHERE id_usuario = ?",
                (user_id,),
            ).fetchone()["count"]
        finally:
            conn.close()
        self.assertEqual(user["email_verificado"], 1)
        self.assertEqual(tokens, 0)

    def test_password_recovery_updates_hash_and_invalidates_tokens(self):
        with patch.object(catalog_app, "_send_account_link", return_value=True) as send:
            response = self.client.post(
                "/cuenta/recuperar",
                data={"correo": "fabio@ejemplo.cl"},
            )
        self.assertEqual(response.status_code, 200)
        token = send.call_args.args[3]

        response = self.client.post(
            f"/cuenta/restablecer/{token}",
            data={
                "contrasena_nueva": "una-clave-restablecida",
                "confirmar_contrasena": "una-clave-restablecida",
            },
        )
        self.assertEqual(response.status_code, 302)
        repeated = self.client.post(
            f"/cuenta/restablecer/{token}",
            data={
                "contrasena_nueva": "otra-clave-restablecida",
                "confirmar_contrasena": "otra-clave-restablecida",
            },
        )
        self.assertEqual(repeated.status_code, 200)
        self.assertIn("ya expiró", repeated.get_data(as_text=True))

        conn = self._get_connection()
        try:
            password_hash = conn.execute(
                "SELECT contrasena FROM usuarios WHERE id_usuario = 1"
            ).fetchone()["contrasena"]
            token_count = conn.execute(
                "SELECT COUNT(*) AS count FROM account_tokens WHERE id_usuario = 1"
            ).fetchone()["count"]
        finally:
            conn.close()
        self.assertTrue(check_password_hash(password_hash, "una-clave-restablecida"))
        self.assertEqual(token_count, 0)

    def test_expired_password_recovery_token_is_rejected(self):
        with patch.object(catalog_app, "_send_account_link", return_value=True) as send:
            self.client.post(
                "/cuenta/recuperar",
                data={"correo": "fabio@ejemplo.cl"},
            )
        token = send.call_args.args[3]
        conn = self._get_connection()
        try:
            conn.execute(
                "UPDATE account_tokens SET vence_en = '2000-01-01T00:00:00Z' "
                "WHERE id_usuario = 1 AND tipo = 'recuperacion'"
            )
            conn.commit()
        finally:
            conn.close()

        response = self.client.get(f"/cuenta/restablecer/{token}")

        self.assertEqual(response.status_code, 200)
        self.assertIn("ya expiró", response.get_data(as_text=True))

    def test_account_deletion_anonymizes_reviews_and_removes_favorites(self):
        with self.client.session_transaction() as user_session:
            user_session["id_usuario"] = 1
            user_session["nombre_usuario"] = "Fabio"
            user_session["rol"] = "usuario"

        response = self.client.post(
            "/cuenta/eliminar",
            data={"contrasena_actual": "123456"},
        )
        self.assertEqual(response.status_code, 302)
        conn = self._get_connection()
        try:
            user = conn.execute(
                "SELECT nombre, correo, rol FROM usuarios WHERE id_usuario = 1"
            ).fetchone()
            favorites = conn.execute(
                "SELECT COUNT(*) AS count FROM favoritos WHERE id_usuario = 1"
            ).fetchone()["count"]
            review = conn.execute(
                "SELECT u.nombre FROM resenas r JOIN usuarios u "
                "ON r.id_usuario = u.id_usuario WHERE r.id_usuario = 1"
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(user["nombre"], "Usuario eliminado")
        self.assertEqual(user["correo"], "eliminado+1@cuenta.invalid")
        self.assertEqual(user["rol"], "usuario")
        self.assertEqual(favorites, 0)
        self.assertEqual(review["nombre"], "Usuario eliminado")

    def test_admin_can_archive_and_restore_item_without_losing_relations(self):
        with self.client.session_transaction() as user_session:
            user_session["id_usuario"] = 4
            user_session["nombre_usuario"] = "Admin"
            user_session["rol"] = "admin"

        response = self.client.post("/items/1/archivar")
        self.assertEqual(response.status_code, 302)
        conn = self._get_connection()
        try:
            state = conn.execute(
                "SELECT activo, archivado FROM items WHERE id_item = 1"
            ).fetchone()
            favorites = conn.execute(
                "SELECT COUNT(*) AS count FROM favoritos WHERE id_item = 1"
            ).fetchone()["count"]
            reviews = conn.execute(
                "SELECT COUNT(*) AS count FROM resenas WHERE id_item = 1"
            ).fetchone()["count"]
        finally:
            conn.close()
        self.assertEqual(state["activo"], 1)
        self.assertEqual(state["archivado"], 1)
        self.assertEqual(favorites, 1)
        self.assertEqual(reviews, 1)
        self.assertEqual(self.client.get("/admin/items-archivados").status_code, 200)

        with self.client.session_transaction() as user_session:
            user_session.clear()
        self.assertEqual(self.client.get("/item/1").status_code, 404)

        with self.client.session_transaction() as user_session:
            user_session["id_usuario"] = 4
            user_session["nombre_usuario"] = "Admin"
            user_session["rol"] = "admin"
        response = self.client.post("/items/1/restaurar")
        self.assertEqual(response.status_code, 302)
        conn = self._get_connection()
        try:
            active = conn.execute(
                "SELECT activo FROM items WHERE id_item = 1"
            ).fetchone()["activo"]
        finally:
            conn.close()
        self.assertEqual(active, 1)

    def test_avatar_upload_is_validated_and_saved_as_webp(self):
        with self.client.session_transaction() as user_session:
            user_session["id_usuario"] = 1
            user_session["nombre_usuario"] = "Fabio"
            user_session["rol"] = "usuario"

        image_buffer = BytesIO()
        Image.new("RGBA", (16, 16), (20, 40, 60, 128)).save(
            image_buffer, format="PNG"
        )
        avatar_dir = Path(self.temp_dir.name) / "avatars"
        with patch("app._AVATAR_UPLOAD_DIR", avatar_dir):
            response = self.client.post(
                "/perfil/foto",
                data={"foto": (BytesIO(image_buffer.getvalue()), "avatar.png")},
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 302)
        conn = self._get_connection()
        try:
            photo_path = conn.execute(
                "SELECT foto_perfil FROM usuarios WHERE id_usuario = 1"
            ).fetchone()["foto_perfil"]
        finally:
            conn.close()
        self.assertTrue(photo_path.startswith("/static/uploads/avatars/"))
        saved_avatar = avatar_dir / Path(photo_path).name
        self.assertTrue(saved_avatar.is_file())
        with Image.open(saved_avatar) as avatar:
            self.assertEqual(avatar.format, "WEBP")
            self.assertEqual(avatar.size, (16, 16))

    def test_avatar_upload_rejects_non_image_files(self):
        with self.client.session_transaction() as user_session:
            user_session["id_usuario"] = 1
            user_session["nombre_usuario"] = "Fabio"
            user_session["rol"] = "usuario"

        avatar_dir = Path(self.temp_dir.name) / "avatars"
        with patch("app._AVATAR_UPLOAD_DIR", avatar_dir):
            response = self.client.post(
                "/perfil/foto",
                data={"foto": (BytesIO(b"not an image"), "avatar.png")},
                content_type="multipart/form-data",
                follow_redirects=True,
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "No pude procesar esa imagen.",
            response.get_data(as_text=True),
        )
        self.assertFalse(avatar_dir.exists())

    def test_profile_photo_migration_preserves_existing_users(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            conn.execute(
                """
                CREATE TABLE usuarios (
                    id_usuario INTEGER PRIMARY KEY,
                    nombre TEXT NOT NULL,
                    correo TEXT NOT NULL,
                    contrasena TEXT NOT NULL,
                    rol TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO usuarios VALUES (1, 'Ana', 'ana@example.test', 'hash', 'usuario')"
            )

            _ensure_profile_photo_column(conn)
            _ensure_email_verification_column(conn)
            user = conn.execute(
                "SELECT nombre, foto_perfil, email_verificado "
                "FROM usuarios WHERE id_usuario = 1"
            ).fetchone()

            self.assertEqual(user["nombre"], "Ana")
            self.assertIsNone(user["foto_perfil"])
            self.assertEqual(user["email_verificado"], 1)
        finally:
            conn.close()

    def test_item_migration_adds_archive_state_without_changing_existing_rows(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            conn.execute(
                """
                CREATE TABLE items (
                    id_item INTEGER PRIMARY KEY,
                    titulo TEXT NOT NULL,
                    descripcion TEXT NOT NULL,
                    categoria TEXT NOT NULL,
                    imagen_url TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO items VALUES (1, 'Legado', '', 'Locales', '/img.svg')"
            )

            _ensure_item_source_columns(conn)
            item = conn.execute(
                "SELECT titulo, activo, archivado FROM items WHERE id_item = 1"
            ).fetchone()

            self.assertEqual(item["titulo"], "Legado")
            self.assertEqual(item["activo"], 1)
            self.assertEqual(item["archivado"], 0)
        finally:
            conn.close()

    def test_production_database_initialization_does_not_seed_demo_users(self):
        path = Path(self.temp_dir.name) / "production.db"
        with patch.dict(os.environ, {"DATABASE_PATH": str(path)}), patch(
            "database.APP_ENV", "production"
        ):
            catalog_database.init_db()

        conn = sqlite3.connect(path)
        try:
            user_count = conn.execute(
                "SELECT COUNT(*) FROM usuarios"
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(user_count, 0)

    def test_production_migration_disables_demo_accounts_only_once(self):
        conn = self._get_connection()
        try:
            with patch("database.APP_ENV", "production"):
                _disable_demo_passwords(conn)
                conn.execute(
                    "UPDATE usuarios SET rol = 'admin', email_verificado = 1 "
                    "WHERE id_usuario = 4"
                )
                conn.commit()
                _disable_demo_passwords(conn)
            admin = conn.execute(
                "SELECT rol, email_verificado FROM usuarios WHERE id_usuario = 4"
            ).fetchone()
            password_hash = conn.execute(
                "SELECT contrasena FROM usuarios WHERE id_usuario = 4"
            ).fetchone()["contrasena"]
        finally:
            conn.close()
        self.assertEqual(admin["rol"], "admin")
        self.assertEqual(admin["email_verificado"], 1)
        self.assertFalse(check_password_hash(password_hash, "123456"))

    def test_backup_contains_consistent_sqlite_snapshot_and_avatar_files(self):
        output_dir = Path(self.temp_dir.name) / "backups"
        avatar_dir = Path(self.temp_dir.name) / "avatars"
        avatar_dir.mkdir()
        (avatar_dir / "profile.webp").write_bytes(b"avatar fixture")

        archive_path = create_backup(
            output_dir,
            database_path=self.db_path,
            avatar_dir=avatar_dir,
        )

        with zipfile.ZipFile(archive_path) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn("catalogo.sqlite3", archive.namelist())
            self.assertIn(
                "static/uploads/avatars/profile.webp",
                archive.namelist(),
            )
            self.assertEqual(
                archive.read("static/uploads/avatars/profile.webp"),
                b"avatar fixture",
            )
            extracted = Path(self.temp_dir.name) / "snapshot.sqlite3"
            extracted.write_bytes(archive.read("catalogo.sqlite3"))

        conn = sqlite3.connect(extracted)
        try:
            review_count = conn.execute(
                "SELECT COUNT(*) FROM resenas"
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(review_count, 3)

    def test_locales_with_commons_photos_appear_first(self):
        image_url = (
            "https://commons.wikimedia.org/wiki/Special:FilePath/"
            "Local%20con%20foto.jpg?width=800"
        )
        conn = self._get_connection()
        try:
            conn.execute(
                """
                INSERT INTO items (
                    titulo, descripcion, categoria, imagen_url, fuente, id_externo
                )
                VALUES ('Zzz local con foto', '', 'Locales', ?, 'osm', 'node/photo-first')
                """,
                (image_url,),
            )
            conn.commit()
        finally:
            conn.close()

        homepage = self.client.get("/catalogo").get_data(as_text=True)
        locale_section = homepage.split("Locales</h2>", 1)[1].split(
            "</section>", 1
        )[0]
        self.assertLess(
            locale_section.index('alt="Zzz local con foto"'),
            locale_section.index('alt="La Bota"'),
        )

        locales = self.client.get("/catalogo?categoria=Locales").get_data(as_text=True)
        self.assertLess(
            locales.index('alt="Zzz local con foto"'),
            locales.index('alt="La Bota"'),
        )


if __name__ == "__main__":
    unittest.main()
