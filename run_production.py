import os

from waitress import serve

from app import APP_ENV, app


if APP_ENV != "production":
    raise SystemExit("Define APP_ENV=production antes de iniciar el servidor.")

serve(
    app,
    host=os.environ.get("HOST", "0.0.0.0"),
    port=int(os.environ.get("PORT", "8000")),
)
