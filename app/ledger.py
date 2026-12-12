"""Ledger operations for the Personal Finance Intelligence system.

All operations run on an application-role connection with the RLS owner
context (`app.current_owner_id`) set to the acting owner. The database
enforces every ledger invariant; this module is a thin, explicit wrapper
that keeps call sites readable and testable.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Sequence

import psycopg
from psycopg.types.json import Json


# ---------------------------------------------------------------------------
# Owner context
# ---------------------------------------------------------------------------

def set_owner(conn: psycopg.Connection, owner_id: uuid.UUID | str) -> None:
    """Bind the connection to an owner for the remainder of the session (RLS)."""
    conn.execute("SELECT set_config('app.current_owner_id', %s, false)", (str(owner_id),))


@dataclass
class LedgerEnv:
    """An owner-scoped connection environment used by services and tests."""

    conn: psycopg.Connection
    owner_id: uuid.UUID

    @classmethod
    def create_fresh_owner(
        cls, conn: psycopg.Connection, display_name: str = "Owner"
    ) -> "LedgerEnv":
        """Create a new owner profile through the application (RLS) path."""
        owner_id = uuid.uuid4()
        set_owner(conn, owner_id)
        conn.execute(
            "INSERT INTO app_profiles (id, display_name) VALUES (%s, %s)",
            (owner_id, display_name),
        )
        return cls(conn=conn, owner_id=owner_id)

    # -- convenience passthroughs -------------------------------------------
    def execute(self, sql: str, params: Sequence[Any] | None = None) -> Any:
        return self.conn.execute(sql, params)

    def commit(self) -> None:
        """Commit and re-establish the RLS owner context.

        PostgreSQL reverts GUC changes made inside a transaction when that
        transaction is aborted; re-setting after every boundary keeps the
        connection usable regardless of statement outcomes.
        """
        self.conn.commit()
        set_owner(self.conn, self.owner_id)

    def rollback(self) -> None:
        """Roll back and re-establish the RLS owner context."""
        self.conn.rollback()
        set_owner(self.conn, self.owner_id)


# ---------------------------------------------------------------------------
# Chart of accounts / financial accounts
# ---------------------------------------------------------------------------

def seed_chart_of_accounts(conn: psycopg.Connection, owner_id: uuid.UUID | str) -> None:
    conn.execute("SELECT seed_default_chart_of_accounts(%s)", (str(owner_id),))


def seed_categories(conn: psycopg.Connection, owner_id: uuid.UUID | str) -> None:
    conn.execute("SELECT seed_default_categories(%s)", (str(owner_id),))


def create_financial_account(
    conn: psycopg.Connection,
    owner_id: uuid.UUID | str,
    name: str,
    provider: str,
    account_type: str,
    currency: str = "GHS",
    is_active: bool = True,
    ingestion_enabled: bool = False,
) -> dict[str, Any]:
    """Create a financial account plus its backing ledger asset account."""
    row = conn.execute(
        "SELECT create_financial_account(%s, %s, %s, %s, %s, %s, %s)",
        (
            str(owner_id),
            name,
            provider,
            account_type,
            currency,
            is_active,
            ingestion_enabled,
        ),
    ).fetchone()
    financial_id = row[0]
    return get_financial_account(conn, financial_id)


def get_financial_account(
    conn: psycopg.Connection, financial_account_id: uuid.UUID | str
) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT fa.id, fa.owner_id, fa.ledger_account_id, fa.name, fa.provider,
               fa.account_type, fa.currency, fa.is_active, fa.ingestion_enabled,
               la.code AS ledger_code, la.normal_balance
        FROM financial_accounts fa
        JOIN ledger_accounts la
          ON la.owner_id = fa.owner_id AND la.id = fa.ledger_account_id
        WHERE fa.id = %s
        """,
        (str(financial_account_id),),
    ).fetchone()
    if row is None:
        raise LookupError("financial account not found (or not visible for owner)")
    keys = (
        "id", "owner_id", "ledger_account_id", "name", "provider",
        "account_type", "currency", "is_active", "ingestion_enabled",
        "ledger_code", "normal_balance",
    )
    return dict(zip(keys, row))


def ledger_account_by_code(conn: psycopg.Connection, code: str) -> dict[str, Any]:
    row = conn.execute(
        """SELECT id, owner_id, code, name, account_type, normal_balance, currency
           FROM ledger_accounts WHERE code = %s""",
        (code,),
    ).fetchone()
    if row is None:
        raise LookupError(f"ledger account with code {code!r} not found")
    keys = ("id", "owner_id", "code", "name", "account_type", "normal_balance", "currency")
    return dict(zip(keys, row))


# ---------------------------------------------------------------------------
# Transactions
# ---------------------------------------------------------------------------

def create_transaction(
    conn: psycopg.Connection,
    transaction_type: str,
    lines: Sequence[tuple[str, int, int]],
    amount_minor: int,
    *,
    description: str | None = None,
    category_id: uuid.UUID | str | None = None,
    occurred_at: str | None = None,
    external_reference: str | None = None,
    status: str = "draft",
    currency: str = "GHS",
    metadata: dict[str, Any] | None = None,
) -> uuid.UUID:
    """Insert a transaction header plus journal lines (still unposted).

    `lines` is a sequence of (ledger_account_id, debit_minor, credit_minor).
    """
    if len(lines) < 2:
        raise ValueError("a transaction requires at least two journal lines")
    tx_id = uuid.uuid4()
    owner_id = _current_owner(conn)
    conn.execute(
        """
        INSERT INTO transactions (
            id, owner_id, transaction_type, status, currency, amount_minor,
            description, category_id, occurred_at, external_reference, metadata
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, COALESCE(%s::timestamptz, now()), %s, %s)
        """,
        (
            tx_id,
            owner_id,
            transaction_type,
            status,
            currency,
            amount_minor,
            description,
            str(category_id) if category_id else None,
            occurred_at,
            external_reference,
            Json(metadata or {}),
        ),
    )
    for ledger_account_id, debit, credit in lines:
        conn.execute(
            """
            INSERT INTO journal_entries (
                owner_id, transaction_id, ledger_account_id, currency,
                debit_minor, credit_minor
            ) VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                owner_id,
                tx_id,
                str(ledger_account_id),
                currency,
                debit,
                credit,
            ),
        )
    return tx_id


def post_transaction(conn: psycopg.Connection, transaction_id: uuid.UUID | str) -> uuid.UUID:
    row = conn.execute(
        "SELECT post_transaction(%s, %s)",
        (_current_owner(conn), str(transaction_id)),
    ).fetchone()
    return row[0]


def reverse_transaction(
    conn: psycopg.Connection,
    transaction_id: uuid.UUID | str,
    reason: str | None = None,
) -> uuid.UUID:
    row = conn.execute(
        "SELECT reverse_transaction(%s, %s, %s)",
        (_current_owner(conn), str(transaction_id), reason),
    ).fetchone()
    return row[0]


def create_transfer(
    conn: psycopg.Connection,
    from_financial_account_id: uuid.UUID | str,
    to_financial_account_id: uuid.UUID | str,
    amount_minor: int,
    *,
    description: str | None = None,
    external_reference: str | None = None,
    occurred_at: str | None = None,
) -> uuid.UUID:
    row = conn.execute(
        "SELECT create_transfer(%s, %s, %s, %s, COALESCE(%s::timestamptz, now()), %s, %s)",
        (
            _current_owner(conn),
            str(from_financial_account_id),
            str(to_financial_account_id),
            amount_minor,
            occurred_at,
            description,
            external_reference,
        ),
    ).fetchone()
    return row[0]


def get_transaction(conn: psycopg.Connection, transaction_id: uuid.UUID | str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT id, owner_id, transaction_type, status, currency, amount_minor,
               description, category_id, occurred_at, external_reference,
               transfer_group_id, reverses_transaction_id, reversed_by_transaction_id,
               metadata
        FROM transactions WHERE id = %s
        """,
        (str(transaction_id),),
    ).fetchone()
    if row is None:
        raise LookupError("transaction not found (or not visible for owner)")
    keys = (
        "id", "owner_id", "transaction_type", "status", "currency", "amount_minor",
        "description", "category_id", "occurred_at", "external_reference",
        "transfer_group_id", "reverses_transaction_id", "reversed_by_transaction_id",
        "metadata",
    )
    return dict(zip(keys, row))


def journal_entries_for(conn: psycopg.Connection, transaction_id: uuid.UUID | str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT je.id, je.ledger_account_id, la.code, la.account_type,
               je.debit_minor, je.credit_minor, je.currency, je.memo
        FROM journal_entries je
        JOIN ledger_accounts la
          ON la.owner_id = je.owner_id AND la.id = je.ledger_account_id
        WHERE je.transaction_id = %s
        ORDER BY je.created_at, je.id
        """,
        (str(transaction_id),),
    ).fetchall()
    keys = ("id", "ledger_account_id", "ledger_code", "account_type", "debit_minor",
            "credit_minor", "currency", "memo")
    return [dict(zip(keys, r)) for r in rows]


# ---------------------------------------------------------------------------
# Balances and totals
# ---------------------------------------------------------------------------

def balances(conn: psycopg.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT financial_account_id, name, provider, account_type, currency,
               is_active, balance_minor
        FROM financial_account_balances
        ORDER BY name
        """
    ).fetchall()
    keys = ("financial_account_id", "name", "provider", "account_type", "currency",
            "is_active", "balance_minor")
    return [dict(zip(keys, r)) for r in rows]


def account_balance(conn: psycopg.Connection, financial_account_id: uuid.UUID | str) -> int:
    row = conn.execute(
        "SELECT balance_minor FROM financial_account_balances WHERE financial_account_id = %s",
        (str(financial_account_id),),
    ).fetchone()
    if row is None:
        raise LookupError("financial account not found in balance view")
    return int(row[0])


def ledger_type_totals(
    conn: psycopg.Connection, account_type: str
) -> dict[str, int]:
    """Posted debit/credit totals for all ledger accounts of a given type."""
    row = conn.execute(
        """
        SELECT COALESCE(SUM(je.debit_minor), 0), COALESCE(SUM(je.credit_minor), 0)
        FROM journal_entries je
        JOIN ledger_accounts la
          ON la.owner_id = je.owner_id AND la.id = je.ledger_account_id
        JOIN transactions t
          ON t.owner_id = je.owner_id AND t.id = je.transaction_id
        WHERE la.account_type = %s AND t.status IN ('posted','reversed')
        """,
        (account_type,),
    ).fetchone()
    return {"debits": int(row[0]), "credits": int(row[1])}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _current_owner(conn: psycopg.Connection) -> str:
    row = conn.execute(
        "SELECT NULLIF(current_setting('app.current_owner_id', true), '')::uuid"
    ).fetchone()
    if row is None or row[0] is None:
        raise RuntimeError(
            "Owner context is not set on this connection. "
            "Call app.ledger.set_owner(conn, owner_id) first."
        )
    return str(row[0])
