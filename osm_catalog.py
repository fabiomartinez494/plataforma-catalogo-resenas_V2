import logging
import ssl
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlparse
from urllib.request import Request, urlopen

import certifi
import osmium


_CHILE_PBF_URL = "https://download.geofabrik.de/south-america/chile-latest.osm.pbf"
_IMAGE_PLACEHOLDER = "/static/img/catalog-placeholder.svg"
_OSM_IMPORT_VERSION = 2
_VENUE_TAGS = ("amenity", "shop", "tourism", "leisure", "craft")
_IGNORED_VALUES = {"abandoned", "construction", "disused", "no", "vacant"}


class OSMImportError(Exception):
    pass


def _urlopen_with_certifi(request, timeout):
    context = ssl.create_default_context(cafile=certifi.where())
    return urlopen(request, timeout=timeout, context=context)


def _venue_type(tags):
    for key in _VENUE_TAGS:
        value = tags.get(key)
        if value and value not in _IGNORED_VALUES:
            return key, value
    return None


def _commons_image_url(tags):
    value = tags.get("wikimedia_commons", "").strip()
    if not value:
        image_url = tags.get("image", "").strip()
        parsed = urlparse(image_url)
        if parsed.netloc.lower() == "upload.wikimedia.org":
            value = unquote(parsed.path.rsplit("/", 1)[-1])
        elif parsed.netloc.lower() == "commons.wikimedia.org":
            path = unquote(parsed.path)
            for prefix in ("/wiki/File:", "/wiki/Special:FilePath/"):
                if path.startswith(prefix):
                    value = path[len(prefix):]
                    break

    if not value:
        return None

    if value.lower().startswith("file:"):
        value = value[5:]
    elif "://" in value:
        parsed = urlparse(value)
        if parsed.netloc.lower() != "commons.wikimedia.org":
            return None
        path = unquote(parsed.path)
        for prefix in ("/wiki/File:", "/wiki/Special:FilePath/"):
            if path.startswith(prefix):
                value = path[len(prefix):]
                break
        else:
            return None

    value = unquote(value).strip().replace("_", " ")
    if not value or ":" in value:
        return None

    encoded_title = quote(value, safe="")
    return (
        "https://commons.wikimedia.org/wiki/Special:FilePath/"
        f"{encoded_title}?width=800"
    )


def _venue_record(tags, osm_id, latitude, longitude):
    name = tags.get("name", "").strip()
    venue_type = _venue_type(tags)
    if not name or not venue_type:
        return None

    type_name = venue_type[1].replace("_", " ")
    description = tags.get("description", "").strip() or f"Tipo de lugar: {type_name}."
    address_parts = [
        tags.get("addr:street", "").strip(),
        tags.get("addr:housenumber", "").strip(),
        tags.get("addr:suburb", "").strip(),
        tags.get("addr:city", "").strip(),
        tags.get("addr:postcode", "").strip(),
    ]
    location = ", ".join(part for part in address_parts if part) or None

    return {
        "id_externo": osm_id,
        "titulo": name,
        "descripcion": description,
        "ubicacion": location,
        "latitud": latitude,
        "longitud": longitude,
        "imagen_url": _commons_image_url(tags) or _IMAGE_PLACEHOLDER,
    }


class _VenueHandler(osmium.SimpleHandler):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        self.count = 0

    def _save(self, tags, osm_id, latitude, longitude):
        record = _venue_record(tags, osm_id, latitude, longitude)
        if not record:
            return
        self.conn.execute(
            """
            INSERT OR REPLACE INTO osm_import_stage (
                id_externo, titulo, descripcion, ubicacion, latitud, longitud,
                imagen_url
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record["id_externo"],
                record["titulo"],
                record["descripcion"],
                record["ubicacion"],
                record["latitud"],
                record["longitud"],
                record["imagen_url"],
            ),
        )
        self.count += 1

    def node(self, node):
        if node.location.valid():
            self._save(
                node.tags,
                f"node/{node.id}",
                node.location.lat,
                node.location.lon,
            )

    def way(self, way):
        coordinates = [
            (node.location.lat, node.location.lon)
            for node in way.nodes
            if node.location.valid()
        ]
        if not coordinates:
            return
        latitude = sum(point[0] for point in coordinates) / len(coordinates)
        longitude = sum(point[1] for point in coordinates) / len(coordinates)
        self._save(way.tags, f"way/{way.id}", latitude, longitude)


def import_osm_file(conn, pbf_path):
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS osm_import_stage (
            id_externo TEXT PRIMARY KEY,
            titulo TEXT NOT NULL,
            descripcion TEXT NOT NULL,
            ubicacion TEXT,
            latitud REAL NOT NULL,
            longitud REAL NOT NULL,
            imagen_url TEXT NOT NULL
        )
        """
    )
    conn.execute("DELETE FROM osm_import_stage")

    handler = _VenueHandler(conn)
    handler.apply_file(str(pbf_path), locations=True, idx="flex_mem")
    if handler.count == 0:
        raise OSMImportError(
            "El extracto de OSM no produjo locales con nombre; no se modificó el catálogo."
        )

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute("UPDATE items SET activo = 0 WHERE fuente = 'osm'")
    rows = conn.execute(
        """
        SELECT id_externo, titulo, descripcion, ubicacion, latitud, longitud,
               imagen_url
        FROM osm_import_stage
        """
    )
    for row in rows:
        conn.execute(
            """
            INSERT INTO items (
                titulo, descripcion, categoria, imagen_url, fuente,
                id_externo, actualizado_fuente, ubicacion, latitud, longitud, activo
            )
            VALUES (?, ?, 'Locales', ?, 'osm', ?, ?, ?, ?, ?, 1)
            ON CONFLICT(fuente, id_externo) DO UPDATE SET
                titulo = excluded.titulo,
                descripcion = excluded.descripcion,
                categoria = excluded.categoria,
                imagen_url = excluded.imagen_url,
                actualizado_fuente = excluded.actualizado_fuente,
                ubicacion = excluded.ubicacion,
                latitud = excluded.latitud,
                longitud = excluded.longitud,
                activo = 1
            """,
            (
                row["titulo"],
                row["descripcion"],
                row["imagen_url"],
                row["id_externo"],
                now,
                row["ubicacion"],
                row["latitud"],
                row["longitud"],
            ),
        )

    logging.info("OSM importó o actualizó %s locales de Chile.", handler.count)
    return handler.count


def _latest_extract_modified():
    request = Request(
        _CHILE_PBF_URL,
        headers={"User-Agent": "PlataformaCatalogoResenas/2.0"},
        method="HEAD",
    )
    try:
        with _urlopen_with_certifi(request, timeout=30) as response:
            return response.headers.get("Last-Modified")
    except HTTPError as error:
        raise OSMImportError(
            f"Geofabrik respondió con HTTP {error.code} al consultar el extracto."
        ) from error
    except (URLError, TimeoutError) as error:
        reason = getattr(error, "reason", error)
        raise OSMImportError(
            f"No se pudo consultar la fecha del extracto de OSM: {reason}"
        ) from error


def _download_extract(destination):
    request = Request(
        _CHILE_PBF_URL,
        headers={"User-Agent": "PlataformaCatalogoResenas/2.0"},
    )
    try:
        with _urlopen_with_certifi(request, timeout=90) as response, open(destination, "wb") as file:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                file.write(chunk)
    except HTTPError as error:
        raise OSMImportError(
            f"Geofabrik respondió con HTTP {error.code} al descargar el extracto."
        ) from error
    except (URLError, TimeoutError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise OSMImportError(f"No se pudo descargar el extracto de OSM: {reason}") from error

    if Path(destination).stat().st_size == 0:
        raise OSMImportError("Geofabrik devolvió un extracto vacío.")


def sync_chile_osm(conn):
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS catalog_sync_state (
            fuente TEXT PRIMARY KEY,
            actualizado TEXT,
            import_version INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    state_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(catalog_sync_state)")
    }
    if "import_version" not in state_columns:
        conn.execute(
            "ALTER TABLE catalog_sync_state "
            "ADD COLUMN import_version INTEGER NOT NULL DEFAULT 0"
        )

    last_modified = _latest_extract_modified()
    previous = conn.execute(
        """
        SELECT actualizado, import_version
        FROM catalog_sync_state
        WHERE fuente = 'osm-chile'
        """
    ).fetchone()
    if (
        last_modified
        and previous
        and previous["actualizado"] == last_modified
        and previous["import_version"] == _OSM_IMPORT_VERSION
    ):
        logging.info("El extracto de OSM no cambió; se omite la descarga.")
        return 0

    with tempfile.TemporaryDirectory(prefix="catalogo-osm-") as temp_dir:
        pbf_path = Path(temp_dir) / "chile-latest.osm.pbf"
        _download_extract(pbf_path)
        imported = import_osm_file(conn, pbf_path)

    if last_modified:
        conn.execute(
            """
            INSERT INTO catalog_sync_state (fuente, actualizado, import_version)
            VALUES ('osm-chile', ?, ?)
            ON CONFLICT(fuente) DO UPDATE SET
                actualizado = excluded.actualizado,
                import_version = excluded.import_version
            """,
            (last_modified, _OSM_IMPORT_VERSION),
        )
    return imported
