import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from osm_catalog import OSMImportError, import_osm_file, sync_chile_osm


_OSM_WITH_TWO_PLACES = """<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6" generator="test">
  <node id="1" lat="-39.815" lon="-73.245">
    <tag k="name" v="Café Centro"/>
    <tag k="amenity" v="cafe"/>
    <tag k="wikimedia_commons" v="File:Café_Centro.jpg"/>
    <tag k="addr:street" v="Calle 1"/>
    <tag k="addr:housenumber" v="25"/>
    <tag k="addr:city" v="Valdivia"/>
  </node>
  <node id="2" lat="-39.816" lon="-73.246"/>
  <node id="3" lat="-39.817" lon="-73.247"/>
  <way id="20">
    <nd ref="2"/>
    <nd ref="3"/>
    <tag k="name" v="Librería Centro"/>
    <tag k="shop" v="books"/>
  </way>
</osm>
"""

_OSM_WITH_ONE_PLACE = """<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6" generator="test">
  <node id="1" lat="-39.815" lon="-73.245">
    <tag k="name" v="Café Centro"/>
    <tag k="amenity" v="cafe"/>
  </node>
</osm>
"""


class OSMCatalogTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(Path("schema.sql").read_text(encoding="utf-8"))
        self.temp_dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.conn.close()
        self.temp_dir.cleanup()

    def _write_extract(self, name, content):
        path = Path(self.temp_dir.name) / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_imports_named_nodes_and_ways_and_deactivates_removed_places(self):
        first_extract = self._write_extract("first.osm", _OSM_WITH_TWO_PLACES)
        imported = import_osm_file(self.conn, first_extract)
        self.conn.commit()

        cafe = self.conn.execute(
            "SELECT id_item, ubicacion, latitud, imagen_url FROM items "
            "WHERE fuente = 'osm' AND id_externo = 'node/1'"
        ).fetchone()
        bookstore = self.conn.execute(
            "SELECT id_item, imagen_url FROM items "
            "WHERE fuente = 'osm' AND id_externo = 'way/20'"
        ).fetchone()
        self.conn.execute(
            "INSERT INTO favoritos (id_usuario, id_item) VALUES (1, ?)",
            (bookstore["id_item"],),
        )
        self.conn.execute(
            """
            INSERT INTO resenas (id_usuario, id_item, calificacion, comentario)
            VALUES (1, ?, 5, 'Reseña propia')
            """,
            (bookstore["id_item"],),
        )
        self.conn.commit()

        second_extract = self._write_extract("second.osm", _OSM_WITH_ONE_PLACE)
        import_osm_file(self.conn, second_extract)
        self.conn.commit()

        bookstore_after = self.conn.execute(
            "SELECT id_item, activo FROM items WHERE fuente = 'osm' AND id_externo = 'way/20'"
        ).fetchone()
        self.assertEqual(imported, 2)
        self.assertEqual(cafe["ubicacion"], "Calle 1, 25, Valdivia")
        self.assertAlmostEqual(cafe["latitud"], -39.815)
        self.assertEqual(
            cafe["imagen_url"],
            "https://commons.wikimedia.org/wiki/Special:FilePath/"
            "Caf%C3%A9%20Centro.jpg?width=800",
        )
        self.assertEqual(
            bookstore["imagen_url"], "/static/img/catalog-placeholder.svg"
        )
        self.assertEqual(bookstore_after["id_item"], bookstore["id_item"])
        self.assertEqual(bookstore_after["activo"], 0)
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM favoritos WHERE id_item = ?",
                (bookstore["id_item"],),
            ).fetchone()[0],
            1,
        )
        self.assertEqual(
            self.conn.execute(
                "SELECT comentario FROM resenas WHERE id_item = ?",
                (bookstore["id_item"],),
            ).fetchone()[0],
            "Reseña propia",
        )

    def test_empty_extract_does_not_deactivate_existing_places(self):
        first_extract = self._write_extract("first.osm", _OSM_WITH_ONE_PLACE)
        import_osm_file(self.conn, first_extract)
        self.conn.commit()
        empty_extract = self._write_extract(
            "empty.osm",
            '<?xml version="1.0"?><osm version="0.6"><node id="99" lat="0" lon="0"/></osm>',
        )

        with self.assertRaises(OSMImportError):
            import_osm_file(self.conn, empty_extract)

        active = self.conn.execute(
            "SELECT activo FROM items WHERE fuente = 'osm' AND id_externo = 'node/1'"
        ).fetchone()
        self.assertEqual(active["activo"], 1)

    def test_osm_sync_does_not_unarchive_an_admin_archived_place(self):
        extract = self._write_extract("archived.osm", _OSM_WITH_ONE_PLACE)
        import_osm_file(self.conn, extract)
        self.conn.execute(
            "UPDATE items SET archivado = 1 WHERE fuente = 'osm' AND id_externo = 'node/1'"
        )
        self.conn.commit()

        import_osm_file(self.conn, extract)

        item = self.conn.execute(
            "SELECT activo, archivado FROM items "
            "WHERE fuente = 'osm' AND id_externo = 'node/1'"
        ).fetchone()
        self.assertEqual(item["activo"], 1)
        self.assertEqual(item["archivado"], 1)

    def test_legacy_sync_state_reimports_once_after_importer_update(self):
        self.conn.execute(
            """
            CREATE TABLE catalog_sync_state (
                fuente TEXT PRIMARY KEY,
                actualizado TEXT
            )
            """
        )
        self.conn.execute(
            "INSERT INTO catalog_sync_state VALUES ('osm-chile', 'Wed, 01 Jan 2025 00:00:00 GMT')"
        )
        self.conn.commit()

        with (
            patch(
                "osm_catalog._latest_extract_modified",
                return_value="Wed, 01 Jan 2025 00:00:00 GMT",
            ),
            patch("osm_catalog._download_extract") as download,
            patch("osm_catalog.import_osm_file", return_value=2) as import_file,
        ):
            imported = sync_chile_osm(self.conn)

        self.assertEqual(imported, 2)
        download.assert_called_once()
        import_file.assert_called_once()
        version = self.conn.execute(
            "SELECT import_version FROM catalog_sync_state WHERE fuente = 'osm-chile'"
        ).fetchone()["import_version"]
        self.assertEqual(version, 2)

        with (
            patch(
                "osm_catalog._latest_extract_modified",
                return_value="Wed, 01 Jan 2025 00:00:00 GMT",
            ),
            patch("osm_catalog._download_extract") as download,
        ):
            imported = sync_chile_osm(self.conn)

        self.assertEqual(imported, 0)
        download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
