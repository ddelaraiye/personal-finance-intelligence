#!/usr/bin/env python3
"""Apply database migrations to a target database.

Usage:
    python scripts/apply_migrations.py --dsn postgresql://postgres@localhost:5432/pfi_dev
    python scripts/apply_migrations.py --dsn ... --ensure-db   # create DB if missing

Environment fallback: PFI_DSN.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg

from app.db import apply_migrations, ensure_database, make_db_dsn


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dsn",
        default=os.environ.get("PFI_DSN", "postgresql://postgres@localhost:5432/pfi_dev"),
        help="Target database DSN (default: PFI_DSN or local pfi_dev)",
    )
    parser.add_argument(
        "--ensure-db", action="store_true", help="Create the target database if it does not exist"
    )
    args = parser.parse_args()

    dbname = psycopg.conninfo.conninfo_to_dict(args.dsn).get("dbname")
    if args.ensure_db and dbname:
        args.dsn = ensure_database(args.dsn, dbname)

    with psycopg.connect(args.dsn, autocommit=True) as conn:
        applied = apply_migrations(conn)
        if applied:
            print(f"Applied {len(applied)} migration(s):")
            for name in applied:
                print(f"  - {name}")
        else:
            print("No pending migrations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
