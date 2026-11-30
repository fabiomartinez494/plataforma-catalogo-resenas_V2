import logging

from dotenv import load_dotenv

from catalog_sources import CatalogSourceError, refresh_provider_items
from database import get_connection
from osm_catalog import OSMImportError, sync_chile_osm


load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


def main():
    conn = get_connection()
    errors = []
    try:
        try:
            refreshed = refresh_provider_items(conn)
            conn.commit()
        except CatalogSourceError as error:
            conn.rollback()
            refreshed = 0
            errors.append(f"proveedores: {error}")

        try:
            imported = sync_chile_osm(conn)
            conn.commit()
        except OSMImportError as error:
            conn.rollback()
            imported = 0
            errors.append(f"OSM: {error}")
    finally:
        conn.close()

    if errors:
        for error in errors:
            logging.error("No se pudo completar la sincronización de %s", error)
        return 1

    logging.info(
        "Sincronización terminada: %s metadatos actualizados y %s locales procesados.",
        refreshed,
        imported,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
