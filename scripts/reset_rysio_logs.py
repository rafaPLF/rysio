"""Reset Rysio log history and ticket transcripts from a verified deployment directory."""

from __future__ import annotations

import argparse
import asyncio
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine


LOG_TABLES = ("audit_logs", "guild_activity", "admin_action_logs", "system_errors")
TRANSCRIPT_NAME = re.compile(r"ticket-[0-9]+-[0-9]+\.html")


class ResetError(Exception):
    pass


@dataclass(frozen=True)
class Transcript:
    path: Path
    size: int
    device: int
    inode: int


def scan_transcripts(directory: Path) -> list[Transcript]:
    if directory.is_symlink() or directory.resolve() != directory:
        raise ResetError("Das Transkriptverzeichnis ist umgeleitet. Bitte prüfe den Installationspfad.")
    if not directory.exists():
        return []
    if not directory.is_dir():
        raise ResetError("Der Transkriptpfad ist kein Verzeichnis.")

    files = []
    for path in directory.iterdir():
        if not TRANSCRIPT_NAME.fullmatch(path.name):
            continue
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise ResetError("Ein Transkriptpfad ist keine reguläre Datei. Abbruch vor dem Löschen.")
        files.append(Transcript(path, info.st_size, info.st_dev, info.st_ino))
    return files


def unlink_transcripts(directory: Path, files: list[Transcript]) -> int:
    removed = 0
    for file in files:
        if directory.is_symlink() or file.path.resolve() != file.path:
            raise ResetError("Das Transkriptziel wurde umgeleitet. Datei-Löschung abgebrochen.")
        try:
            info = file.path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino) != (file.device, file.inode):
            raise ResetError("Ein Transkript wurde während des Resets ersetzt. Datei-Löschung abgebrochen.")
        file.path.unlink()
        removed += 1
    return removed


async def counts(connection: AsyncConnection, tables: set[str], ticket_paths: bool) -> dict[str, int]:
    result = {}
    for table in LOG_TABLES:
        if table in tables:
            result[table] = int(await connection.scalar(text(f"SELECT COUNT(*) FROM {table}")))
    if ticket_paths:
        result["Ticket-Transkriptverweise"] = int(await connection.scalar(
            text("SELECT COUNT(*) FROM tickets WHERE transcript_path IS NOT NULL")
        ))
    return result


async def reset(project: Path, *, apply: bool = False) -> bool:
    project = project.resolve(strict=True)
    if not (project / "bot" / "launcher.py").is_file() or not (project / ".env").is_file():
        raise ResetError("Bitte den Installationsordner mit bot/launcher.py und .env angeben.")
    root = project / "transcripts"
    files = scan_transcripts(root)
    raw_url = dotenv_values(project / ".env").get("DATABASE_URL")
    if not raw_url:
        raise ResetError("DATABASE_URL fehlt in der .env der gewählten Installation.")
    url = make_url(raw_url)
    if url.drivername == "sqlite+aiosqlite":
        if not url.database or url.database == ":memory:":
            raise ResetError("Bitte eine vorhandene SQLite-Datei auswählen.")
        database = (project / url.database).resolve(strict=True)
        if not database.is_file():
            raise ResetError("Das konfigurierte SQLite-Ziel ist keine Datei.")
        url = url.set(database=str(database))
    elif url.drivername != "postgresql+asyncpg":
        raise ResetError("Unterstützt werden Rysios asynchrone SQLite- und PostgreSQL-Treiber.")

    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            tables = set(await connection.run_sync(lambda conn: inspect(conn).get_table_names()))
            if not {"tickets", "audit_logs", "guild_settings"}.issubset(tables):
                raise ResetError("Die Datenbank sieht nicht wie eine Rysio-Installation aus.")
            ticket_columns = await connection.run_sync(lambda conn: inspect(conn).get_columns("tickets"))
            ticket_paths = any(column["name"] == "transcript_path" for column in ticket_columns)
            if ticket_paths:
                paths = (await connection.execute(text(
                    "SELECT DISTINCT transcript_path FROM tickets WHERE transcript_path IS NOT NULL"
                ))).scalars()
                for value in paths:
                    path = (project / value).resolve()
                    if path.parent != root or not TRANSCRIPT_NAME.fullmatch(path.name):
                        raise ResetError("Ein Transkriptverweis liegt außerhalb des erwarteten Bereichs. Prüfe den Speicherort vor dem Reset.")

            print(f"Installation: {project} ({url.get_backend_name()})")
            for name, count in (await counts(connection, tables, ticket_paths)).items():
                print(f"{name}: {count}")
            print(f"HTML-Transkripte: {len(files)} Dateien, {sum(file.size for file in files)} Byte")
            if not apply:
                print("Vorschau: nichts gelöscht. Zum Ausführen --apply angeben.")
                return True

            for table in LOG_TABLES:
                if table in tables:
                    await connection.execute(text(f"DELETE FROM {table}"))
            if ticket_paths:
                await connection.execute(text("UPDATE tickets SET transcript_path = NULL WHERE transcript_path IS NOT NULL"))

        print("Datenbank-Reset abgeschlossen.")
        removed = unlink_transcripts(root, files)
        print(f"HTML-Transkripte gelöscht: {removed}")
        async with engine.connect() as connection:
            remaining = await counts(connection, tables, ticket_paths)
        remaining_files = len(scan_transcripts(root))
        if any(remaining.values()) or remaining_files:
            print(f"Verbleibende Protokolle oder neue Einträge: {remaining}; HTML-Dateien: {remaining_files}.")
            return False
        print("Kontrolle: keine Einträge und keine HTML-Transkripte im gelöschten Umfang.")
        return True
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir", required=True, type=Path, help="Installationsverzeichnis des Bots")
    parser.add_argument("--apply", action="store_true", help="Reset tatsächlich ausführen (Standard: Vorschau)")
    args = parser.parse_args()
    try:
        return 0 if asyncio.run(reset(args.project_dir, apply=args.apply)) else 1
    except ResetError as error:
        parser.exit(1, f"{error}\n")
    except (OSError, SQLAlchemyError, ValueError) as error:
        parser.exit(1, f"Reset unterbrochen ({type(error).__name__}). Installation und Zugriff prüfen, dann erneut eine Vorschau ausführen.\n")


if __name__ == "__main__":
    raise SystemExit(main())
