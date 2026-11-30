import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from catalog_sources import (
    CatalogRecord,
    _normalize_tmdb_movie,
    refresh_provider_items,
    upsert_catalog_records,
)
from database import _ensure_item_source_columns, _expire_tmdb_cache


class CatalogSourceTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(Path("schema.sql").read_text(encoding="utf-8"))

    def tearDown(self):
        self.conn.close()

    def test_tmdb_normalization_uses_our_site_rating_only(self):
        record = _normalize_tmdb_movie(
            {
                "id": 123,
                "title": "Una película",
                "overview": "Sinopsis",
                "poster_path": None,
                "vote_average": 9.8,
            }
        )

        self.assertEqual(record.external_id, "123")
        self.assertEqual(record.description, "Sinopsis")
        self.assertEqual(record.image_url, "/static/img/catalog-placeholder.svg")
        self.assertFalse(hasattr(record, "rating"))

    def test_upsert_preserves_item_id_reviews_and_favorites(self):
        original = CatalogRecord("tmdb", "123", "Original", "Old", "/old.jpg")
        item_id = upsert_catalog_records(self.conn, "Películas", [original])[0]
        self.conn.execute(
            "INSERT INTO favoritos (id_usuario, id_item) VALUES (1, ?)",
            (item_id,),
        )
        self.conn.execute(
            """
            INSERT INTO resenas (id_usuario, id_item, calificacion, comentario)
            VALUES (1, ?, 5, 'Reseña propia')
            """,
            (item_id,),
        )
        self.conn.commit()

        updated = CatalogRecord("tmdb", "123", "Actualizada", "New", "/new.jpg")
        updated_id = upsert_catalog_records(self.conn, "Películas", [updated])[0]
        self.conn.commit()

        self.assertEqual(updated_id, item_id)
        item = self.conn.execute(
            "SELECT titulo, descripcion FROM items WHERE id_item = ?", (item_id,)
        ).fetchone()
        self.assertEqual(tuple(item), ("Actualizada", "New"))
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM favoritos WHERE id_item = ?", (item_id,)
            ).fetchone()[0],
            1,
        )
        self.assertEqual(
            self.conn.execute(
                "SELECT comentario FROM resenas WHERE id_item = ?", (item_id,)
            ).fetchone()[0],
            "Reseña propia",
        )

    def test_expired_tmdb_metadata_is_cleared_without_deleting_item(self):
        record = CatalogRecord("tmdb", "123", "Antigua", "Descripción", "/old.jpg")
        item_id = upsert_catalog_records(self.conn, "Películas", [record])[0]
        self.conn.execute(
            "UPDATE items SET actualizado_fuente = '2000-01-01T00:00:00+00:00' "
            "WHERE id_item = ?",
            (item_id,),
        )

        _expire_tmdb_cache(self.conn)

        item = self.conn.execute(
            """
            SELECT id_item, titulo, descripcion, actualizado_fuente,
                   fuente, id_externo, activo
            FROM items WHERE id_item = ?
            """,
            (item_id,),
        ).fetchone()
        self.assertEqual(item["id_item"], item_id)
        self.assertEqual(item["titulo"], "Contenido temporalmente no disponible")
        self.assertEqual(item["descripcion"], "")
        self.assertIsNone(item["actualizado_fuente"])
        self.assertIsNone(item["fuente"])
        self.assertIsNone(item["id_externo"])
        self.assertEqual(item["activo"], 0)

    def test_expiration_is_safe_before_items_table_exists(self):
        conn = sqlite3.connect(":memory:")
        _expire_tmdb_cache(conn)
        conn.close()

    def test_existing_database_migration_adds_columns_without_recreating_items(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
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
            "INSERT INTO items VALUES (42, 'Conservar', 'Texto', 'Películas', '/x.jpg')"
        )

        _ensure_item_source_columns(conn)

        item = conn.execute(
            "SELECT id_item, titulo, activo FROM items WHERE id_item = 42"
        ).fetchone()
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(items)")
        }
        self.assertEqual(tuple(item), (42, "Conservar", 1))
        self.assertTrue({"fuente", "id_externo", "ubicacion", "activo"} <= columns)
        conn.close()

    def test_weekly_refresh_updates_provider_rows_without_changing_internal_ids(self):
        item_ids = upsert_catalog_records(
            self.conn,
            "Películas",
            [CatalogRecord("tmdb", "123", "Anterior", "Viejo", "/old.jpg")],
        )
        with patch(
            "catalog_sources._fetch_tmdb_movie",
            return_value=CatalogRecord("tmdb", "123", "Actual", "Nuevo", "/new.jpg"),
        ):
            refreshed = refresh_provider_items(self.conn)

        item = self.conn.execute(
            "SELECT id_item, titulo, descripcion FROM items WHERE fuente = 'tmdb'"
        ).fetchone()
        self.assertEqual(refreshed, 1)
        self.assertEqual(item["id_item"], item_ids[0])
        self.assertEqual(item["titulo"], "Actual")
        self.assertEqual(item["descripcion"], "Nuevo")


if __name__ == "__main__":
    unittest.main()
