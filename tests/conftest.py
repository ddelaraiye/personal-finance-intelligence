"""Acceptance test fixtures.

Strategy per ACCEPTANCE_TESTS.md "Definition of pass":
- a FRESH database is created for the test session, migrations applied to it;
- application operations run through the `pfi_app` role with RLS owner
  context, i.e. the same path production code must use;
- each test gets its own owner and is rolled back at teardown, so tests
  cannot contaminate one another;
- database-level integrity is exercised directly (constraint trigger,
  guards, RLS), not only through Python helpers.
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from app.db import apply_migrations
from app.ledger import LedgerEnv

REPO_ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = REPO_ROOT / "db" / "migrations"

ADMIN_DSN = os.environ.get("PFI_TEST_DSN", "postgresql://postgres@localhost:5432/postgres")
TEST_DB_NAME = os.environ.get("PFI_TEST_DB", "pfi_test")
APP_ROLE = os.environ.get("PFI_TEST_APP_ROLE", "pfi_app")


@pytest.fixture(scope="session")
def test_db_dsn():
    """Create a fresh test database, apply migrations, yield its DSN."""
    admin = psycopg.connect(ADMIN_DSN, autocommit=True)
    admin.execute(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}" WITH (FORCE)')
    admin.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')

    dsn = make_conninfo(ADMIN_DSN, dbname=TEST_DB_NAME)
    conn = psycopg.connect(dsn, autocommit=True)
    applied = apply_migrations(conn, MIGRATIONS_DIR)
    conn.close()
    assert applied, "expected at least one migration to be applied to the fresh database"

    yield dsn

    admin.execute(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}" WITH (FORCE)')
    admin.close()


@pytest.fixture()
def env(test_db_dsn):
    """A fresh owner on an app-role connection (rolled back at teardown)."""
    conn = psycopg.connect(make_conninfo(test_db_dsn, user=APP_ROLE))
    environment = LedgerEnv.create_fresh_owner(conn, display_name="Test Owner")
    environment.conn.execute("SELECT seed_default_chart_of_accounts(%s)", (str(environment.owner_id),))
    environment.conn.execute("SELECT seed_default_categories(%s)", (str(environment.owner_id),))
    yield environment
    conn.rollback()
    conn.close()


@pytest.fixture()
def accounts(env):
    """The three initial accounts plus common ledger account handles."""
    from app.ledger import create_financial_account, ledger_account_by_code

    wallet1 = create_financial_account(
        env.conn, env.owner_id, "MTN MoMo Wallet 1", "MTN", "mobile_money"
    )
    wallet2 = create_financial_account(
        env.conn, env.owner_id, "MTN MoMo Wallet 2", "MTN", "mobile_money"
    )
    cash = create_financial_account(
        env.conn, env.owner_id, "Physical Cash", "CASH", "cash"
    )
    return {
        "wallet1": wallet1,
        "wallet2": wallet2,
        "cash": cash,
        "food": ledger_account_by_code(env.conn, "5000"),
        "income": ledger_account_by_code(env.conn, "4000"),
        "allowance": ledger_account_by_code(env.conn, "4100"),
        "withdrawal_fees": ledger_account_by_code(env.conn, "5500"),
        "misc_expense": ledger_account_by_code(env.conn, "5990"),
    }
