"""Shared helpers for the M3 purchase/behavioural test suites."""

from __future__ import annotations

import uuid

from app.ledger import create_transaction, post_transaction


def post_expense(
    env,
    accounts,
    amount_minor: int,
    *,
    description: str = "test expense",
    expense_ledger: dict | None = None,
    account: dict | None = None,
    occurred_at: str | None = None,
) -> uuid.UUID:
    """Post an expense transaction from an account (wallet or cash)."""
    expense_ledger = expense_ledger or accounts["misc_expense"]
    account = account or accounts["wallet1"]
    tx_id = create_transaction(
        env.conn,
        "expense",
        [
            (expense_ledger["id"], amount_minor, 0),
            (account["ledger_account_id"], 0, amount_minor),
        ],
        amount_minor,
        description=description,
        occurred_at=occurred_at,
    )
    post_transaction(env.conn, tx_id)
    return tx_id


def post_transfer(
    env,
    accounts,
    amount_minor: int,
    description: str = "test transfer",
) -> uuid.UUID:
    from app.ledger import create_transfer

    return create_transfer(
        env.conn,
        accounts["wallet1"]["id"],
        accounts["wallet2"]["id"],
        amount_minor,
        description=description,
    )
