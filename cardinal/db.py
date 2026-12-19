from importlib.resources import files

import psycopg

from .settings import Settings


def migrate(settings: Settings) -> None:
    migrations = files("cardinal").joinpath("migrations")
    with psycopg.connect(settings.database_url, connect_timeout=5) as connection:
        connection.execute("SELECT pg_advisory_xact_lock(670284103)")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS cardinal_migrations (
                name text PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        applied = {row[0] for row in connection.execute("SELECT name FROM cardinal_migrations")}
        for migration in sorted(migrations.iterdir(), key=lambda entry: entry.name):
            if migration.name.endswith(".sql") and migration.name not in applied:
                connection.execute(migration.read_text(encoding="utf-8"))
                connection.execute(
                    "INSERT INTO cardinal_migrations (name) VALUES (%s)",
                    (migration.name,),
                )


def check_database(settings: Settings) -> None:
    with psycopg.connect(settings.database_url, connect_timeout=5) as connection:
        applied = {row[0] for row in connection.execute("SELECT name FROM cardinal_migrations")}
        migrations = files("cardinal").joinpath("migrations")
        if any(entry.name not in applied for entry in migrations.iterdir()
               if entry.name.endswith(".sql")):
            raise RuntimeError("Run cardinal migrate first.")
