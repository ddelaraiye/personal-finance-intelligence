"""Manual cash transaction service (Milestone 2 deliverable).

Manual entry is a first-class ingestion source (INGESTION_SPEC section 1:
"Physical cash | Manual entry"). A manual entry is explicit user intent, so
it posts immediately; an optional client-supplied idempotency key makes
retries safe: the same key can never produce a second transaction
(uq_transaction_sources_owner_source_key backs this at the database).

Supported events (double-entry per ACCOUNTING_RULES):
  expense         money leaves an account (cash or wallet) into expense
  income          money arrives into an account from income
  cash_deposit    cash account -> wallet asset
  cash_withdrawal wallet asset -> cash account (+ separate fee component)
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from psycopg.types.json import Json

from app.ingestion.journals import JournalMappingError
from app.ledger import LedgerEnv, create_transaction, ledger_account_by_code, post_transaction

_MANUAL_EVENT_TYPES = frozenset({"expense", "income", "cash_deposit", "cash_withdrawal"})


def _minor(amount: int | Decimal) -> int:
    """Guard integer minor units end to end (AT-020: no float drift)."""
    if isinstance(amount, Decimal):
        if amount != amount.to_integral_value():
            raise JournalMappingError("manual amounts must be whole minor units")
        return int(amount)
    if not isinstance(amount, int):
        raise JournalMappingError("manual amounts must be integers (minor units)")
    return amount


def record_manual_cash_transaction(
    env: LedgerEnv,
    *,
    event_type: str,
    amount_minor: int,
    account_id: uuid.UUID | str | None = None,
    wallet_id: uuid.UUID | str | None = None,
    cash_account_id: uuid.UUID | str | None = None,
    fee_minor: int = 0,
    category_code: str | None = None,
    description: str | None = None,
    occurred_at: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Record and post one manual transaction.

    Returns {"transaction_id": ..., "duplicate": bool, "status": ...}.
    With an idempotency_key, a retry returns the original transaction and
    reports duplicate=True instead of posting again.
    """
    if event_type not in _MANUAL_EVENT_TYPES:
        raise ValueError(f"unsupported manual event type {event_type!r}")
    amount = _minor(amount_minor)
    fee = _minor(fee_minor)
    if amount <= 0:
        raise ValueError("amount_minor must be positive")
    if fee < 0:
        raise ValueError("fee_minor cannot be negative")

    if idempotency_key:
        existing = env.execute(
            """
            SELECT ts.transaction_id, t.status
            FROM transaction_sources ts
            JOIN transactions t ON t.owner_id = ts.owner_id AND t.id = ts.transaction_id
            WHERE ts.owner_id = %s AND ts.source_type = 'manual' AND ts.source_key = %s
            LIMIT 1
            """,
            (str(env.owner_id), idempotency_key),
        ).fetchone()
        if existing:
            return {
                "transaction_id": str(existing[0]),
                "duplicate": True,
                "status": existing[1],
            }

    def _account(aid: uuid.UUID | str | None, label: str) -> dict:
        if aid is None:
            raise ValueError(f"{label} is required for {event_type}")
        row = env.execute(
            """
            SELECT fa.id, fa.ledger_account_id, fa.name, fa.currency
            FROM financial_accounts fa
            WHERE fa.id = %s AND fa.is_active = true
            """,
            (str(aid),),
        ).fetchone()
        if row is None:
            raise LookupError(f"{label} not found (or not visible/inactive for owner)")
        return {"id": row[0], "ledger_account_id": row[1], "name": row[2], "currency": row[3]}

    if event_type in ("expense", "income"):
        account = _account(account_id, "account_id")
        lines: list[tuple[str, int, int]] = []
        if event_type == "expense":
            code = category_code or "5990"
            expense = ledger_account_by_code(env.conn, code)
            total = amount + fee
            lines.append((expense["id"], amount, 0))
            if fee:
                fees = ledger_account_by_code(env.conn, "5500")
                lines.append((fees["id"], fee, 0))
            lines.append((account["ledger_account_id"], 0, total))
            header_amount, tx_type = total, "expense"
        else:
            income = ledger_account_by_code(env.conn, "4000")
            lines.append((account["ledger_account_id"], amount, 0))
            lines.append((income["id"], 0, amount))
            header_amount, tx_type = amount, "income"
        used_accounts = [account]
    else:
        cash = _account(cash_account_id, "cash_account_id")
        wallet = _account(wallet_id, "wallet_id")
        if cash["currency"] != wallet["currency"]:
            raise JournalMappingError("cash and wallet currencies must match")
        lines = []
        if event_type == "cash_deposit":
            lines.append((wallet["ledger_account_id"], amount, 0))
            lines.append((cash["ledger_account_id"], 0, amount))
            header_amount, tx_type = amount, "cash_deposit"
        else:  # cash_withdrawal
            fees = ledger_account_by_code(env.conn, "5500")
            lines.append((cash["ledger_account_id"], amount, 0))
            if fee:
                lines.append((fees["id"], fee, 0))
            lines.append((wallet["ledger_account_id"], 0, amount + fee))
            header_amount, tx_type = amount + fee, "cash_withdrawal"
        used_accounts = [cash, wallet]

    transaction_id = create_transaction(
        env.conn,
        tx_type,
        lines,
        header_amount,
        description=description or f"Manual {event_type}",
        occurred_at=occurred_at,
        status="draft",
        metadata={"manual": {"idempotency_key": idempotency_key, "event_type": event_type}},
    )
    post_transaction(env.conn, transaction_id)
    env.execute(
        """
        INSERT INTO transaction_sources (owner_id, transaction_id, source_type, source_key)
        VALUES (%s, %s, 'manual', %s)
        """,
        (str(env.owner_id), str(transaction_id), idempotency_key),
    )
    return {
        "transaction_id": str(transaction_id),
        "duplicate": False,
        "status": "posted",
        "accounts": [str(a["id"]) for a in used_accounts],
    }
