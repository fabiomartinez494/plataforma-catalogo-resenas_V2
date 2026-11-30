import argparse
import os
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from database import get_database_path


_AVATAR_DIRECTORY = Path(__file__).parent / "static" / "uploads" / "avatars"


def create_backup(output_dir, database_path=None, avatar_dir=None):
    source_path = Path(database_path or get_database_path()).expanduser()
    if not source_path.is_file():
        raise FileNotFoundError(f"No existe la base de datos: {source_path}")

    destination_dir = Path(output_dir).expanduser()
    destination_dir.mkdir(parents=True, exist_ok=True)
    avatar_directory = Path(avatar_dir or _AVATAR_DIRECTORY)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    archive_path = destination_dir / f"catalogo-backup-{timestamp}.zip"
    temporary_archive = None

    try:
        with tempfile.TemporaryDirectory(dir=destination_dir) as temporary_dir:
            snapshot_path = Path(temporary_dir) / "catalogo.sqlite3"
            source = sqlite3.connect(source_path)
            try:
                snapshot = sqlite3.connect(snapshot_path)
                try:
                    source.backup(snapshot)
                    integrity = snapshot.execute("PRAGMA integrity_check").fetchone()[0]
                    if integrity != "ok":
                        raise sqlite3.DatabaseError(
                            f"La copia SQLite no pasó integrity_check: {integrity}"
                        )
                finally:
                    snapshot.close()
            finally:
                source.close()

            descriptor, temporary_name = tempfile.mkstemp(
                dir=destination_dir, prefix=".catalogo-backup-", suffix=".tmp"
            )
            os.close(descriptor)
            temporary_archive = Path(temporary_name)
            with zipfile.ZipFile(
                temporary_archive, "w", compression=zipfile.ZIP_DEFLATED
            ) as archive:
                archive.write(snapshot_path, "catalogo.sqlite3")
                if avatar_directory.is_dir():
                    for avatar in sorted(avatar_directory.iterdir()):
                        if avatar.is_file() and not avatar.is_symlink():
                            archive.write(
                                avatar,
                                f"static/uploads/avatars/{avatar.name}",
                            )

        with zipfile.ZipFile(temporary_archive, "r") as archive:
            corrupt_file = archive.testzip()
            if corrupt_file is not None:
                raise zipfile.BadZipFile(
                    f"El respaldo contiene un archivo dañado: {corrupt_file}"
                )
        os.replace(temporary_archive, archive_path)
        temporary_archive = None
        return archive_path
    finally:
        if temporary_archive is not None and temporary_archive.exists():
            temporary_archive.unlink()


def main():
    parser = argparse.ArgumentParser(
        description="Crea un respaldo coherente de SQLite y los avatares."
    )
    parser.add_argument(
        "--output-dir",
        default="backups",
        help="Directorio de destino (por defecto: backups)",
    )
    args = parser.parse_args()
    archive_path = create_backup(args.output_dir)
    print(f"Respaldo verificado creado: {archive_path}")


if __name__ == "__main__":
    main()
