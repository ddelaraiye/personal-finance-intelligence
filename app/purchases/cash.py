"""Cash purchase integration (Milestone 3).

A newly recorded cash purchase is ONE operation with two facts:

1. a posted cash expense transaction — created by the EXISTING Milestone 2
   manual cash service (`record_manual_cash_transaction`, reuse not a second
   expenditure system);
2. a corresponding purchase funding allocation — linking the posted
   transaction to the purchase record, so ledger-confirmed expenditure and
   the purchase model agree without double counting.

The purchase total equals the transaction header amount (goods + any fee):
the fee is part of what was actually paid for the purchase, and the
allocation must never exceed the transaction amount (database-enforced).

Everything runs inside the caller's transaction: if any step fails, nothing
is committed (no posted transaction without its purchase link and vice versa).

Historical or incomplete purchases (no confirmed ledger funding) are recorded
with create_purchase instead and remain distinguishable through the
reconciliation views (funding_state='unfunded', ledger_confirmed=false).
"""

from __future__ import annotations

import uuid
from typing import Any

from app.ingestion.manual import record_manual_cash_transaction
from app.ledger import LedgerEnv
from app.purchases.service import (
    allocate_funding,
    allocations_for,
    complete_purchase,
    create_purchase,
    funding_summary,
    get_purchase,
    get_transaction_amount,
)


def record_cash_purchase(
    env: LedgerEnv,
    *,
    description: str,
    amount_minor: int,
    cash_account_id: uuid.UUID | str,
    fee_minor: int = 0,
    category_code: str | None = None,
    purchased_at: str | None = None,
    notes: str | None = None,
    idempotency_key: str | None = None,
    complete: bool = True,
) -> dict[str, Any]:
    """Record a cash purchase end to end.

    Returns {"purchase_id", "transaction_id", "allocated_minor",
    "funding_state", "duplicate"}.

    With idempotency_key, a retry returns the original purchase and reports
    duplicate=True instead of creating a second purchase or transaction.
    """
    # Idempotent replay: the purchase source_key identifies the whole flow.
    if idempotency_key:
        existing = env.execute(
            """
            SELECT id FROM purchase_records
            WHERE owner_id = %s AND source_key = %s
            """,
            (str(env.owner_id), idempotency_key),
        ).fetchone()
        if existing:
            purchase = get_purchase(env, existing[0])
            summary = funding_summary(env, purchase["purchase_id"])
            tx_ids = [
                a["transaction_id"]
                for a in allocations_for(env, purchase["purchase_id"], active_only=True)
            ]
            return {
                "purchase_id": str(purchase["purchase_id"]),
                "transaction_id": str(tx_ids[0]) if tx_ids else None,
                "allocated_minor": summary["allocated_active_minor"],
                "funding_state": summary["funding_state"],
                "duplicate": True,
            }

    total_minor = amount_minor + fee_minor  # what was actually paid

    purchase = create_purchase(
        env,
        description=description,
        purchased_at=purchased_at,
        total_minor=total_minor,
        notes=notes,
        source_key=idempotency_key,
    )

    # Reuse the Milestone 2 manual cash service: posted expense transaction
    # with fee as a separate journal component (same path as manual entries).
    result = record_manual_cash_transaction(
        env,
        event_type="expense",
        amount_minor=amount_minor,
        account_id=cash_account_id,
        fee_minor=fee_minor,
        category_code=category_code,
        description=description,
        occurred_at=purchased_at,
        idempotency_key=idempotency_key,
    )
    transaction_id = result["transaction_id"]
    tx_amount = get_transaction_amount(env, transaction_id)

    # Fund the purchase with the posted transaction's full header amount
    # (goods + fee). The allocation is DB-capped at the transaction amount.
    allocate_funding(env, purchase["purchase_id"], transaction_id, tx_amount)

    if complete:
        complete_purchase(env, purchase["purchase_id"])

    summary = funding_summary(env, purchase["purchase_id"])
    return {
        "purchase_id": str(purchase["purchase_id"]),
        "transaction_id": str(transaction_id),
        "allocated_minor": summary["allocated_active_minor"],
        "funding_state": summary["funding_state"],
        "duplicate": False,
    }
