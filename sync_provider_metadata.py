import logging

from dotenv import load_dotenv

from catalog_sources import CatalogSourceError, refresh_provider_items
from database import get_connection


load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


def main():
    conn = get_connection()
    try:
        refreshed = refresh_provider_items(conn)
        conn.commit()
    except CatalogSourceError as error:
        conn.rollback()
        logging.error("No se pudo completar la sincronización: %s", error)
        return 1
    finally:
        conn.close()

    logging.info("Metadatos actualizados para %s ítems.", refreshed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
