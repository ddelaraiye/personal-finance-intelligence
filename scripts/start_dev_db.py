#!/usr/bin/env python3
"""Start a local PostgreSQL server without a system installation.

Uses the `embedded-postgres` package (self-contained PostgreSQL binaries).
Safe to re-run: an already-initialised and running cluster is reused.

Environment:
    PFI_PGDATA  data directory (default: ~/.pfi/pgdata)
    PFI_PORT    port (default: 5432)

Prints the server URI on success. The server keeps running after this
script exits.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

try:
    from embedded_postgres import PostgresServer
except ImportError:
    print("embedded-postgres is not installed: pip install -r requirements-dev.txt", file=sys.stderr)
    raise SystemExit(1)


def main() -> int:
    pgdata = Path(os.environ.get("PFI_PGDATA", "~/.pfi/pgdata")).expanduser()
    pgdata.mkdir(parents=True, exist_ok=True)
    server = PostgresServer(pgdata, cleanup_mode=None)
    uri = server.get_uri("postgres")
    print("PostgreSQL is running.")
    print(f"  pgdata: {pgdata}")
    print(f"  uri:    {uri}")
    print("Next: python scripts/apply_migrations.py --dsn '<uri-with-dbname>' --ensure-db")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
