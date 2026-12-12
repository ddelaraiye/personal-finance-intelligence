"""AT-001 .. AT-005: Accounts and ownership."""

from __future__ import annotations

import uuid

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from app.ledger import (
    LedgerEnv,
    balances,
    create_financial_account,
    post_transaction,
    set_owner,
)


# ---------------------------------------------------------------------------
# AT-001: two MTN wallets stay distinct
# ---------------------------------------------------------------------------

def test_at001_two_mtn_wallets_remain_distinct(env):
    wallet1 = create_financial_account(env.conn, env.owner_id, "MTN MoMo Wallet 1", "MTN", "mobile_money")
    wallet2 = create_financial_account(env.conn, env.owner_id, "MTN MoMo Wallet 2", "MTN", "mobile_money")

    # Distinct financial account ids and distinct backing ledger accounts.
    assert wallet1["id"] != wallet2["id"]
    assert wallet1["ledger_account_id"] != wallet2["ledger_account_id"]
    assert wallet1["name"] == "MTN MoMo Wallet 1"
    assert wallet2["name"] == "MTN MoMo Wallet 2"
    assert wallet1["provider"] == wallet2["provider"] == "MTN"

    rows = {b["financial_account_id"]: b for b in balances(env.conn)}
    assert wallet1["id"] in rows and wallet2["id"] in rows
    assert rows[wallet1["id"]]["balance_minor"] == 0
    assert rows[wallet2["id"]]["balance_minor"] == 0

    # Posting to one wallet must not move the other.
    tx = env.conn.execute(
        """
        INSERT INTO transactions (owner_id, transaction_type, amount_minor, description)
        VALUES (%s, 'expense', 5000, 'isolation check')
        RETURNING id
        """,
        (str(env.owner_id),),
    ).fetchone()[0]
    env.conn.execute(
        """
        INSERT INTO journal_entries (owner_id, transaction_id, ledger_account_id, debit_minor, credit_minor)
        VALUES (%s, %s, %s, 5000, 0), (%s, %s, %s, 0, 5000)
        """,
        (str(env.owner_id), tx, wallet1["ledger_account_id"],
         str(env.owner_id), tx, wallet2["ledger_account_id"]),
    )
    post_transaction(env.conn, tx)
    b = {x["financial_account_id"]: x["balance_minor"] for x in balances(env.conn)}
    assert b[wallet1["id"]] == 5000
    assert b[wallet2["id"]] == -5000


# ---------------------------------------------------------------------------
# AT-002: physical cash account
# ---------------------------------------------------------------------------

def test_at002_physical_cash_account(env):
    cash = create_financial_account(env.conn, env.owner_id, "Physical Cash", "CASH", "cash")
    assert cash["provider"] == "CASH"
    assert cash["account_type"] == "cash"
    assert cash["ledger_code"].startswith("1")  # asset series
    assert cash["normal_balance"] == "debit"
    assert cash["currency"] == "GHS"


# ---------------------------------------------------------------------------
# AT-003: Telecel can exist inactive without ingestion
# ---------------------------------------------------------------------------

def test_at003_telecel_exists_inactive_without_ingestion(env):
    telecel = create_financial_account(
        env.conn,
        env.owner_id,
        "Telecel Cash",
        "TELECEL",
        "mobile_money",
        is_active=False,
        ingestion_enabled=False,
    )
    assert telecel["is_active"] is False
    assert telecel["ingestion_enabled"] is False

    # Represented in the balance view, but no postings occur while inactive:
    # the transfer function refuses to touch an inactive account.
    b = {x["financial_account_id"]: x for x in balances(env.conn)}
    assert telecel["id"] in b
    assert b[telecel["id"]]["balance_minor"] == 0

    wallet = create_financial_account(env.conn, env.owner_id, "MTN MoMo Wallet 1", "MTN", "mobile_money")
    with pytest.raises(psycopg.errors.RaiseException, match="inactive"):
        env.conn.execute(
            "SELECT create_transfer(%s, %s, %s, %s)",
            (str(env.owner_id), str(wallet["id"]), str(telecel["id"]), 1000),
        )


# ---------------------------------------------------------------------------
# AT-004: owner isolation (RLS)
# ---------------------------------------------------------------------------

def test_at004_owner_cannot_read_or_write_another_owners_data(env, test_db_dsn):
    # Owner A (the env fixture) has a wallet and a posted transaction.
    # Committed so the second connection sees it (RLS, not isolation levels,
    # must be what hides it from owner B).
    wallet_a = create_financial_account(env.conn, env.owner_id, "MTN MoMo Wallet 1", "MTN", "mobile_money")
    tx = env.conn.execute(
        """
        INSERT INTO transactions (owner_id, transaction_type, amount_minor, description)
        VALUES (%s, 'expense', 2550, 'owner A private expense')
        RETURNING id
        """,
        (str(env.owner_id),),
    ).fetchone()[0]
    env.conn.execute(
        """
        INSERT INTO journal_entries (owner_id, transaction_id, ledger_account_id, debit_minor, credit_minor)
        VALUES (%s, %s, %s, 2550, 0), (%s, %s, %s, 0, 2550)
        """,
        (str(env.owner_id), tx, wallet_a["ledger_account_id"],
         str(env.owner_id), tx, wallet_a["ledger_account_id"]),
    )
    post_transaction(env.conn, tx)
    env.commit()

    # Owner B on a separate app-role connection.
    conn_b = psycopg.connect(make_conninfo(test_db_dsn, user="pfi_app"))
    env_b = LedgerEnv.create_fresh_owner(conn_b, display_name="Other Owner")
    try:
        # Reads return no rows (fail closed).
        assert conn_b.execute(
            "SELECT count(*) FROM financial_accounts WHERE owner_id = %s", (str(env.owner_id),)
        ).fetchone()[0] == 0
        assert conn_b.execute(
            "SELECT count(*) FROM transactions WHERE owner_id = %s", (str(env.owner_id),)
        ).fetchone()[0] == 0
        assert conn_b.execute(
            "SELECT count(*) FROM app_profiles WHERE id = %s", (str(env.owner_id),)
        ).fetchone()[0] == 0
        # The balance view exposes only B's own accounts.
        names = {x["name"] for x in balances(conn_b)}
        assert "MTN MoMo Wallet 1" not in names

        # Writes against A's rows are silently scoped to zero rows.
        cur = conn_b.execute(
            "UPDATE transactions SET description = 'hijacked' WHERE owner_id = %s",
            (str(env.owner_id),),
        )
        assert cur.rowcount == 0

        # Cross-owner posting function call fails closed.
        with pytest.raises(psycopg.errors.RaiseException, match="Transaction not found for owner"):
            post_transaction(conn_b, tx)
        conn_b.rollback()
        set_owner(conn_b, env_b.owner_id)

        # Inserting a journal line for A's transaction is rejected.
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn_b.execute(
                """
                INSERT INTO journal_entries (owner_id, transaction_id, ledger_account_id, debit_minor, credit_minor)
                VALUES (%s, %s, %s, 1, 0)
                """,
                (str(env_b.owner_id), tx, wallet_a["ledger_account_id"]),
            )
        conn_b.rollback()
        set_owner(conn_b, env_b.owner_id)

        # Inserting a row attributed to A's owner id violates the RLS policy.
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn_b.execute(
                "INSERT INTO transactions (owner_id, transaction_type, amount_minor) VALUES (%s, 'expense', 100)",
                (str(env.owner_id),),
            )
        conn_b.rollback()
        set_owner(conn_b, env_b.owner_id)
    finally:
        conn_b.rollback()
        conn_b.close()

    # A's data is unchanged by all of B's attempts.
    row = env.conn.execute(
        "SELECT description, status FROM transactions WHERE id = %s", (tx,)
    ).fetchone()
    assert row[0] == "owner A private expense"
    assert row[1] == "posted"


def test_at004_unset_owner_context_fails_closed(test_db_dsn):
    conn = psycopg.connect(make_conninfo(test_db_dsn, user="pfi_app"))
    try:
        assert conn.execute("SELECT count(*) FROM transactions").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM financial_account_balances").fetchone()[0] == 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# AT-005: financial account maps to a same-owner asset ledger account
# ---------------------------------------------------------------------------

def test_at005_financial_account_maps_to_same_owner_asset_ledger(env, test_db_dsn):
    # Valid mapping through the controlled function.
    wallet = create_financial_account(env.conn, env.owner_id, "MTN MoMo Wallet 1", "MTN", "mobile_money")
    env.commit()  # make the ledger row visible to other connections
    row = env.conn.execute(
        """
        SELECT la.account_type, la.owner_id
        FROM financial_accounts fa
        JOIN ledger_accounts la ON la.owner_id = fa.owner_id AND la.id = fa.ledger_account_id
        WHERE fa.id = %s
        """,
        (wallet["id"],),
    ).fetchone()
    assert row[0] == "asset"
    assert row[1] == env.owner_id

    # A financial account pointing at ANOTHER owner's ledger account is
    # rejected: the currency guard sees no RLS-visible ledger account (NULL
    # currency) and/or the composite foreign key finds no matching row.
    conn_b = psycopg.connect(make_conninfo(test_db_dsn, user="pfi_app"))
    env_b = LedgerEnv.create_fresh_owner(conn_b, display_name="Other Owner")
    try:
        with pytest.raises((psycopg.errors.ForeignKeyViolation, psycopg.errors.RaiseException)):
            conn_b.execute(
                """
                INSERT INTO financial_accounts
                    (owner_id, ledger_account_id, name, provider, account_type)
                VALUES (%s, %s, 'Hijack Attempt', 'MTN', 'mobile_money')
                """,
                (str(env_b.owner_id), str(wallet["ledger_account_id"])),
            )
    finally:
        conn_b.rollback()
        conn_b.close()


# ---------------------------------------------------------------------------
# Seed idempotency (supports account provisioning)
# ---------------------------------------------------------------------------

def test_seed_functions_are_idempotent(env):
    env.conn.execute("SELECT seed_default_chart_of_accounts(%s)", (str(env.owner_id),))
    env.conn.execute("SELECT seed_default_categories(%s)", (str(env.owner_id),))
    count = env.conn.execute("SELECT count(*) FROM ledger_accounts WHERE is_system").fetchone()[0]
    assert count == 12
    categories = env.conn.execute("SELECT count(*) FROM transaction_categories").fetchone()[0]
    assert categories == 12
