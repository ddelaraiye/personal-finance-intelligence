"""Database helpers: migration runner and connection utilities.

The migration runner tracks applied migrations in a `schema_migrations`
table and executes each migration file inside its own transaction (the
SQL files contain their own BEGIN/COMMIT blocks and are executed with an
autocommit connection, matching psql semantics).
"""

from __future__ import annotations

from pathlib import Path

import psycopg

REPO_ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = REPO_ROOT / "db" / "migrations"

SCHEMA_MIGRATIONS_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    migration text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


def connect_admin(dsn: str) -> psycopg.Connection:
    """Open an administration connection (autocommit)."""
    return psycopg.connect(dsn, autocommit=True)


def ensure_database(admin_dsn: str, dbname: str) -> str:
    """Create `dbname` on the same server if missing; return its DSN."""
    with connect_admin(make_db_dsn(admin_dsn, "postgres")) as admin:
        exists = admin.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)
        ).fetchone()
        if not exists:
            admin.execute(f'CREATE DATABASE "{dbname}"')
    return make_db_dsn(admin_dsn, dbname)


def make_db_dsn(dsn: str, dbname: str) -> str:
    return psycopg.conninfo.make_conninfo(dsn, dbname=dbname)


def applied_migrations(conn: psycopg.Connection) -> list[str]:
    rows = conn.execute("SELECT migration FROM schema_migrations ORDER BY migration").fetchall()
    return [r[0] for r in rows]


def apply_migrations(conn: psycopg.Connection, migrations_dir: str | Path = MIGRATIONS_DIR) -> list[str]:
    """Apply all pending forward migrations, in filename order.

    Files ending in `.down.sql` are rollback scripts and are skipped.
    Returns the list of migration names applied by this call.
    """
    conn.autocommit = True
    conn.execute(SCHEMA_MIGRATIONS_SQL)

    already = set(applied_migrations(conn))
    pending = sorted(
        p
        for p in Path(migrations_dir).glob("*.sql")
        if not p.name.endswith(".down.sql") and p.name not in already
    )

    applied_now: list[str] = []
    for path in pending:
        sql = path.read_text(encoding="utf-8")
        # The file manages its own BEGIN/COMMIT; executed on an autocommit
        # connection so any failure rolls the whole file back server-side.
        conn.execute(sql)
        conn.execute("INSERT INTO schema_migrations (migration) VALUES (%s)", (path.name,))
        applied_now.append(path.name)
    return applied_now


def rollback_migrations(
    conn: psycopg.Connection, migrations_dir: str | Path = MIGRATIONS_DIR
) -> list[str]:
    """Roll back applied migrations in reverse order using *.down.sql files.

    Returns the list of migration names rolled back by this call.
    """
    conn.autocommit = True
    applied = applied_migrations(conn)
    rolled_back: list[str] = []
    for name in reversed(applied):
        down_path = Path(migrations_dir) / f"{name.rsplit('.sql', 1)[0]}.down.sql"
        if not down_path.exists():
            raise RuntimeError(f"No rollback script for migration {name}: {down_path} missing")
        conn.execute(down_path.read_text(encoding="utf-8"))
        conn.execute("DELETE FROM schema_migrations WHERE migration = %s", (name,))
        rolled_back.append(name)
    return rolled_back
