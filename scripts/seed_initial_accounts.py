#!/usr/bin/env python3
"""Seed a development owner with the initial accounts.

Creates (through the application/RLS path, as the pfi_app role):
  - an owner profile
  - the default chart of accounts and categories
  - MTN MoMo Wallet 1, MTN MoMo Wallet 2 (distinct), Physical Cash
  - optionally: Telecel Cash as an inactive account (--with-telecel)

All accounts are created with ingestion disabled; ingestion is enabled by
the acquisition milestone, never by the seed script.

Usage:
    python scripts/seed_initial_accounts.py --dsn postgresql://postgres@localhost:5432/pfi_dev

Environment fallback: PFI_DSN. Migrations must already be applied
(see scripts/apply_migrations.py).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg
from psycopg.conninfo import make_conninfo

from app.ledger import (
    LedgerEnv,
    balances,
    create_financial_account,
)

APP_ROLE = os.environ.get("PFI_APP_ROLE", "pfi_app")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dsn",
        default=os.environ.get("PFI_DSN", "postgresql://postgres@localhost:5432/pfi_dev"),
        help="Target database DSN (default: PFI_DSN or local pfi_dev)",
    )
    parser.add_argument("--owner-name", default="Primary Owner")
    parser.add_argument("--with-telecel", action="store_true",
                        help="also create the deferred, inactive Telecel Cash account")
    args = parser.parse_args()

    dsn = make_conninfo(args.dsn, user=APP_ROLE)
    conn = psycopg.connect(dsn)
    env = LedgerEnv.create_fresh_owner(conn, display_name=args.owner_name)

    create_financial_account(conn, env.owner_id, "MTN MoMo Wallet 1", "MTN", "mobile_money")
    create_financial_account(conn, env.owner_id, "MTN MoMo Wallet 2", "MTN", "mobile_money")
    create_financial_account(conn, env.owner_id, "Physical Cash", "CASH", "cash")
    if args.with_telecel:
        create_financial_account(
            conn, env.owner_id, "Telecel Cash", "TELECEL", "mobile_money",
            is_active=False, ingestion_enabled=False,
        )

    conn.commit()

    print(f"Owner '{args.owner_name}' created: {env.owner_id}")
    print("Accounts:")
    for b in balances(conn):
        flags = []
        if not b["is_active"]:
            flags.append("inactive")
        print(f"  - {b['name']:<22} {b['provider']:<8} balance={b['balance_minor']} pesewas"
              + ("  [" + ", ".join(flags) + "]" if flags else ""))
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
