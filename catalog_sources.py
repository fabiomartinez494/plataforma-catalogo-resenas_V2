import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class CatalogSourceError(Exception):
    pass


@dataclass(frozen=True)
class CatalogRecord:
    source: str
    external_id: str
    title: str
    description: str
    image_url: str
    location: str | None = None
    latitude: float | None = None
    longitude: float | None = None


_IMAGE_PLACEHOLDER = "/static/img/catalog-placeholder.svg"
_IGDB_TOKEN: str | None = None
_IGDB_TOKEN_EXPIRES_AT = 0.0


def _request_json(request):
    try:
        with urlopen(request, timeout=12) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise CatalogSourceError(
            f"El proveedor respondió con HTTP {error.code}."
        ) from error
    except URLError as error:
        raise CatalogSourceError(
            "No se pudo conectar con el proveedor de catálogo."
        ) from error
    except TimeoutError as error:
        raise CatalogSourceError(
            "La consulta al proveedor de catálogo excedió el tiempo de espera."
        ) from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CatalogSourceError(
            "El proveedor devolvió una respuesta inválida."
        ) from error


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _normalize_tmdb_movie(movie):
    if not isinstance(movie, dict) or movie.get("id") is None:
        return None
    poster_path = _text(movie.get("poster_path"))
    return CatalogRecord(
        source="tmdb",
        external_id=str(movie["id"]),
        title=_text(movie.get("title")) or "Película sin título",
        description=_text(movie.get("overview")),
        image_url=(
            f"https://image.tmdb.org/t/p/w500{poster_path}"
            if poster_path
            else _IMAGE_PLACEHOLDER
        ),
    )


def _normalize_igdb_game(game):
    if not isinstance(game, dict) or game.get("id") is None:
        return None
    cover = game.get("cover")
    image_id = cover.get("image_id") if isinstance(cover, dict) else None
    return CatalogRecord(
        source="igdb",
        external_id=str(game["id"]),
        title=_text(game.get("name")) or "Videojuego sin título",
        description=_text(game.get("summary")),
        image_url=(
            f"https://images.igdb.com/igdb/image/upload/t_cover_big/{image_id}.jpg"
            if isinstance(image_id, str) and image_id
            else _IMAGE_PLACEHOLDER
        ),
    )


def search_tmdb(query):
    token = os.environ.get("TMDB_READ_ACCESS_TOKEN", "").strip()
    if not token:
        raise CatalogSourceError(
            "Falta configurar TMDB_READ_ACCESS_TOKEN para buscar películas."
        )

    params = urlencode({"query": query, "language": "es-CL", "include_adult": "false"})
    request = Request(
        f"https://api.themoviedb.org/3/search/movie?{params}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    payload = _request_json(request)
    if not isinstance(payload, dict):
        raise CatalogSourceError("TMDB devolvió una respuesta inválida.")
    results = payload.get("results", [])
    if not isinstance(results, list):
        raise CatalogSourceError("TMDB devolvió una lista de resultados inválida.")

    records = []
    for movie in results[:10]:
        record = _normalize_tmdb_movie(movie)
        if record:
            records.append(record)
    return records


def _get_igdb_token():
    global _IGDB_TOKEN, _IGDB_TOKEN_EXPIRES_AT

    if _IGDB_TOKEN and time.monotonic() < _IGDB_TOKEN_EXPIRES_AT - 60:
        return _IGDB_TOKEN

    client_id = os.environ.get("IGDB_CLIENT_ID", "").strip()
    client_secret = os.environ.get("IGDB_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise CatalogSourceError(
            "Faltan IGDB_CLIENT_ID o IGDB_CLIENT_SECRET para buscar videojuegos."
        )

    params = urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "client_credentials",
        }
    )
    request = Request(
        f"https://id.twitch.tv/oauth2/token?{params}",
        data=b"",
        method="POST",
    )
    payload = _request_json(request)
    if not isinstance(payload, dict):
        raise CatalogSourceError("Twitch devolvió credenciales inválidas para IGDB.")
    token = payload.get("access_token")
    expires_in = payload.get("expires_in")
    if not isinstance(token, str) or not isinstance(expires_in, (int, float)):
        raise CatalogSourceError("Twitch devolvió credenciales inválidas para IGDB.")

    _IGDB_TOKEN = token
    _IGDB_TOKEN_EXPIRES_AT = time.monotonic() + expires_in
    return token


def search_igdb(query):
    client_id = os.environ.get("IGDB_CLIENT_ID", "").strip()
    if not client_id:
        raise CatalogSourceError("Falta configurar IGDB_CLIENT_ID.")

    token = _get_igdb_token()
    escaped_query = query.replace("\\", "\\\\").replace('"', '\\"')
    body = (
        f'fields name,summary,cover.image_id; search "{escaped_query}"; '
        "limit 10; where version_parent = null;"
    ).encode("utf-8")
    request = Request(
        "https://api.igdb.com/v4/games",
        data=body,
        headers={
            "Client-ID": client_id,
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "text/plain",
        },
        method="POST",
    )
    payload = _request_json(request)
    if not isinstance(payload, list):
        raise CatalogSourceError("IGDB devolvió una lista de resultados inválida.")

    records = []
    for game in payload[:10]:
        record = _normalize_igdb_game(game)
        if record:
            records.append(record)
    return records


def search_provider(source, query):
    if source == "tmdb":
        return search_tmdb(query)
    if source == "igdb":
        return search_igdb(query)
    raise CatalogSourceError("La fuente solicitada no está disponible.")


def upsert_catalog_records(conn, category, records):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    item_ids = []
    for record in records:
        conn.execute(
            """
            INSERT INTO items (
                titulo, descripcion, categoria, imagen_url,
                fuente, id_externo, actualizado_fuente,
                ubicacion, latitud, longitud, activo
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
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
                record.title,
                record.description,
                category,
                record.image_url,
                record.source,
                record.external_id,
                now,
                record.location,
                record.latitude,
                record.longitude,
            ),
        )
        row = conn.execute(
            "SELECT id_item FROM items WHERE fuente = ? AND id_externo = ?",
            (record.source, record.external_id),
        ).fetchone()
        item_ids.append(row["id_item"])
    return item_ids


def _fetch_tmdb_movie(external_id):
    try:
        movie_id = int(external_id)
    except (TypeError, ValueError) as error:
        raise CatalogSourceError("El identificador de película de TMDB no es válido.") from error

    token = os.environ.get("TMDB_READ_ACCESS_TOKEN", "").strip()
    if not token:
        raise CatalogSourceError(
            "Falta configurar TMDB_READ_ACCESS_TOKEN para actualizar películas."
        )

    params = urlencode({"language": "es-CL"})
    request = Request(
        f"https://api.themoviedb.org/3/movie/{movie_id}?{params}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    payload = _request_json(request)
    record = _normalize_tmdb_movie(payload)
    if not record:
        raise CatalogSourceError("TMDB no devolvió los datos de la película.")
    return record


def _fetch_igdb_game(external_id):
    try:
        game_id = int(external_id)
    except (TypeError, ValueError) as error:
        raise CatalogSourceError("El identificador de videojuego de IGDB no es válido.") from error

    client_id = os.environ.get("IGDB_CLIENT_ID", "").strip()
    if not client_id:
        raise CatalogSourceError("Falta configurar IGDB_CLIENT_ID.")
    token = _get_igdb_token()
    request = Request(
        "https://api.igdb.com/v4/games",
        data=(
            f"fields name,summary,cover.image_id; where id = {game_id}; limit 1;"
        ).encode("utf-8"),
        headers={
            "Client-ID": client_id,
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "text/plain",
        },
        method="POST",
    )
    payload = _request_json(request)
    if not isinstance(payload, list) or not payload:
        raise CatalogSourceError("IGDB no devolvió los datos del videojuego.")
    record = _normalize_igdb_game(payload[0])
    if not record:
        raise CatalogSourceError("IGDB devolvió datos de videojuego inválidos.")
    return record


def refresh_provider_items(conn):
    rows = conn.execute(
        """
        SELECT id_item, categoria, fuente, id_externo
        FROM items
        WHERE fuente IN ('tmdb', 'igdb')
        ORDER BY id_item
        """
    ).fetchall()
    refreshed = 0
    for row in rows:
        if row["fuente"] == "tmdb":
            record = _fetch_tmdb_movie(row["id_externo"])
        else:
            if refreshed:
                time.sleep(0.26)
            record = _fetch_igdb_game(row["id_externo"])
        upsert_catalog_records(conn, row["categoria"], [record])
        refreshed += 1
    return refreshed
