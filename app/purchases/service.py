"""Purchase domain services (Milestone 3).

Thin, explicit wrappers around the SQL functions introduced by migration 003,
following the Milestone 1/2 convention: every invariant is enforced by the
database (lifecycle guard trigger, allocation capacity constraint triggers,
composite same-owner foreign keys, RLS); this layer keeps call sites readable
and returns plain dictionaries.

Conceptual separation (never silently counted twice):
- purchase value        purchase_records.total_minor — what the user declares
- funding allocation    purchase_funding rows — portion of a posted expense
                        transaction attributed to the purchase (active while
                        released_at IS NULL; capped per transaction by the
                        database)
- ledger value          transactions.amount_minor — what the ledger confirms
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any, Sequence

from app.ledger import LedgerEnv


def _minor(amount: int | Decimal, label: str = "amount") -> int:
    """Money crosses this boundary as integers only (AT-020 discipline)."""
    if isinstance(amount, Decimal):
        if amount != amount.to_integral_value():
            raise ValueError(f"{label} must be whole minor units")
        return int(amount)
    if not isinstance(amount, int):
        raise ValueError(f"{label} must be an integer (minor units)")
    return amount


def _uuid(value: uuid.UUID | str) -> str:
    return str(value)


# ---------------------------------------------------------------------------
# Purchase lifecycle
# ---------------------------------------------------------------------------

def create_purchase(
    env: LedgerEnv,
    *,
    description: str | None = None,
    purchased_at: str | None = None,
    total_minor: int | None = None,
    currency: str = "GHS",
    notes: str | None = None,
    source_key: str | None = None,
) -> dict[str, Any]:
    """Create a purchase record in draft state.

    total_minor may be None for incomplete/historical records ("total known,
    details missing" and the reverse are both supported). source_key makes the
    recording retryable: the same key can never produce a second purchase.
    """
    if source_key:
        existing = env.execute(
            """
            SELECT id, owner_id, description, purchased_at, currency,
                   total_minor, status, notes, source_key, created_at
            FROM purchase_records
            WHERE owner_id = %s AND source_key = %s
            """,
            (str(env.owner_id), source_key),
        ).fetchone()
        if existing:
            return purchase_from_row(existing)

    purchase_id = env.execute(
        """
        SELECT create_purchase(%s, %s, COALESCE(%s::timestamptz, NULL), %s, %s, %s, %s)
        """,
        (
            str(env.owner_id),
            description,
            purchased_at,
            total_minor,
            currency,
            notes,
            source_key,
        ),
    ).fetchone()[0]
    return get_purchase(env, purchase_id)


def purchase_from_row(row: Sequence[Any]) -> dict[str, Any]:
    keys = (
        "purchase_id", "owner_id", "description", "purchased_at", "currency",
        "total_minor", "status", "notes", "source_key", "created_at",
    )
    return dict(zip(keys, row))


_PURCHASE_SELECT = """
SELECT id, owner_id, description, purchased_at, currency, total_minor,
       status, notes, source_key, created_at
FROM purchase_records
WHERE owner_id = %s AND id = %s
"""


def get_purchase(env: LedgerEnv, purchase_id: uuid.UUID | str) -> dict[str, Any]:
    row = env.execute(_PURCHASE_SELECT, (str(env.owner_id), _uuid(purchase_id))).fetchone()
    if row is None:
        raise LookupError("purchase not found (or not visible for owner)")
    return purchase_from_row(row)


def list_purchases(
    env: LedgerEnv,
    *,
    status: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    sql = _PURCHASE_SELECT.replace(
        "WHERE owner_id = %s AND id = %s",
        "WHERE owner_id = %s" + (" AND status = %s" if status else ""),
    ) + " ORDER BY created_at DESC, id LIMIT %s"
    params: list[Any] = [str(env.owner_id)]
    if status:
        params.append(status)
    params.append(limit)
    rows = env.execute(sql, tuple(params)).fetchall()
    return [purchase_from_row(r) for r in rows]


def update_purchase(
    env: LedgerEnv,
    purchase_id: uuid.UUID | str,
    *,
    description: str | None = None,
    purchased_at: str | None = None,
    total_minor: int | None = None,
    notes: str | None = None,
    currency: str | None = None,
) -> dict[str, Any]:
    """Update editable purchase fields (NULL arguments leave values unchanged).

    Cancelled purchases are immutable at the database; a lowered total that
    would over-fund the purchase is rejected by a constraint trigger at commit.
    """
    env.execute(
        """
        SELECT update_purchase(%s, %s, %s, COALESCE(%s::timestamptz, NULL), %s, %s, %s)
        """,
        (
            str(env.owner_id),
            _uuid(purchase_id),
            description,
            purchased_at,
            total_minor,
            notes,
            currency,
        ),
    )
    return get_purchase(env, purchase_id)


def complete_purchase(env: LedgerEnv, purchase_id: uuid.UUID | str) -> dict[str, Any]:
    env.execute(
        "SELECT complete_purchase(%s, %s)",
        (str(env.owner_id), _uuid(purchase_id)),
    )
    return get_purchase(env, purchase_id)


def cancel_purchase(env: LedgerEnv, purchase_id: uuid.UUID | str) -> dict[str, Any]:
    """Cancel a purchase. Active allocations must be released first (database)."""
    env.execute(
        "SELECT cancel_purchase(%s, %s)",
        (str(env.owner_id), _uuid(purchase_id)),
    )
    return get_purchase(env, purchase_id)


# ---------------------------------------------------------------------------
# Purchase items
# ---------------------------------------------------------------------------

_ITEM_SELECT = """
SELECT id, owner_id, purchase_id, name, quantity, unit, amount_minor, notes, created_at
FROM purchase_items
WHERE owner_id = %s AND id = %s
"""


def _item_from_row(row: Sequence[Any]) -> dict[str, Any]:
    keys = ("item_id", "owner_id", "purchase_id", "name", "quantity", "unit",
            "amount_minor", "notes", "created_at")
    return dict(zip(keys, row))


def add_item(
    env: LedgerEnv,
    purchase_id: uuid.UUID | str,
    *,
    name: str,
    quantity: float | Decimal | None = None,
    unit: str | None = None,
    amount_minor: int | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Add an item to a purchase. Itemisation is optional and may be partial."""
    if not name or not name.strip():
        raise ValueError("item name must not be empty")
    if amount_minor is not None:
        amount_minor = _minor(amount_minor, "amount_minor")
        if amount_minor < 0:
            raise ValueError("amount_minor cannot be negative")
    if quantity is not None and quantity < 0:
        raise ValueError("quantity cannot be negative")
    item_id = env.execute(
        """
        INSERT INTO purchase_items (
            owner_id, purchase_id, name, quantity, unit, amount_minor, notes
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            str(env.owner_id),
            _uuid(purchase_id),
            name.strip(),
            quantity,
            unit,
            amount_minor,
            notes,
        ),
    ).fetchone()[0]
    return get_item(env, item_id)


def get_item(env: LedgerEnv, item_id: uuid.UUID | str) -> dict[str, Any]:
    row = env.execute(_ITEM_SELECT, (str(env.owner_id), _uuid(item_id))).fetchone()
    if row is None:
        raise LookupError("purchase item not found (or not visible for owner)")
    return _item_from_row(row)


def items_for(env: LedgerEnv, purchase_id: uuid.UUID | str) -> list[dict[str, Any]]:
    rows = env.execute(
        _ITEM_SELECT.replace(
            "WHERE owner_id = %s AND id = %s",
            "WHERE owner_id = %s AND purchase_id = %s",
        )
        + " ORDER BY created_at, id",
        (str(env.owner_id), _uuid(purchase_id)),
    ).fetchall()
    return [_item_from_row(r) for r in rows]


def update_item(
    env: LedgerEnv,
    item_id: uuid.UUID | str,
    *,
    name: str | None = None,
    quantity: float | Decimal | None = None,
    unit: str | None = None,
    amount_minor: int | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    if amount_minor is not None:
        amount_minor = _minor(amount_minor, "amount_minor")
        if amount_minor < 0:
            raise ValueError("amount_minor cannot be negative")
    row = env.execute(
        """
        UPDATE purchase_items
        SET name = COALESCE(%s, name),
            quantity = COALESCE(%s, quantity),
            unit = COALESCE(%s, unit),
            amount_minor = COALESCE(%s, amount_minor),
            notes = COALESCE(%s, notes)
        WHERE owner_id = %s AND id = %s
        RETURNING id
        """,
        (name, quantity, unit, amount_minor, notes, str(env.owner_id), _uuid(item_id)),
    ).fetchone()
    if row is None:
        raise LookupError("purchase item not found (or not visible for owner)")
    return get_item(env, item_id)


# ---------------------------------------------------------------------------
# Funding allocations
# ---------------------------------------------------------------------------

def allocate_funding(
    env: LedgerEnv,
    purchase_id: uuid.UUID | str,
    transaction_id: uuid.UUID | str,
    allocated_minor: int,
) -> dict[str, Any]:
    """Attribute part of a posted expense transaction to a purchase.

    Database-enforced guarantees (eager in allocate_purchase_funding and again
    at COMMIT via constraint triggers): transaction is posted and of type
    'expense'; per-transaction active allocations never exceed the transaction
    amount; known purchase totals are never over-funded; competing allocators
    are serialised by row locks.
    """
    allocated_minor = _minor(allocated_minor, "allocated_minor")
    env.execute(
        "SELECT allocate_purchase_funding(%s, %s, %s, %s)",
        (str(env.owner_id), _uuid(purchase_id), _uuid(transaction_id), allocated_minor),
    )
    return funding_summary(env, purchase_id)


def release_funding(
    env: LedgerEnv,
    purchase_id: uuid.UUID | str,
    transaction_id: uuid.UUID | str,
    reason: str | None = None,
) -> dict[str, Any]:
    """Release an active allocation (kept as history, stops counting)."""
    env.execute(
        "SELECT release_purchase_funding(%s, %s, %s, %s)",
        (str(env.owner_id), _uuid(purchase_id), _uuid(transaction_id), reason),
    )
    return funding_summary(env, purchase_id)


def allocations_for(
    env: LedgerEnv,
    purchase_id: uuid.UUID | str,
    *,
    active_only: bool = False,
) -> list[dict[str, Any]]:
    sql = """
        SELECT pf.transaction_id, pf.allocated_minor, pf.created_at,
               pf.released_at, pf.released_reason, pf.note,
               t.status AS transaction_status, t.transaction_type,
               t.description AS transaction_description
        FROM purchase_funding pf
        JOIN transactions t
          ON t.owner_id = pf.owner_id AND t.id = pf.transaction_id
        WHERE pf.owner_id = %s AND pf.purchase_id = %s
    """
    if active_only:
        sql += " AND pf.released_at IS NULL"
    sql += " ORDER BY pf.created_at, pf.transaction_id"
    rows = env.execute(sql, (str(env.owner_id), _uuid(purchase_id))).fetchall()
    keys = (
        "transaction_id", "allocated_minor", "created_at", "released_at",
        "released_reason", "note", "transaction_status", "transaction_type",
        "transaction_description",
    )
    return [dict(zip(keys, r)) for r in rows]


def funding_summary(env: LedgerEnv, purchase_id: uuid.UUID | str) -> dict[str, Any]:
    """Reconciliation row for one purchase (from purchase_reconciliation)."""
    row = env.execute(
        """
        SELECT purchase_id, total_minor, item_detail_minor, allocated_active_minor,
               funding_state, ledger_confirmed, status, currency
        FROM purchase_reconciliation
        WHERE owner_id = %s AND purchase_id = %s
        """,
        (str(env.owner_id), _uuid(purchase_id)),
    ).fetchone()
    if row is None:
        raise LookupError("purchase not found (or not visible for owner)")
    keys = (
        "purchase_id", "total_minor", "item_detail_minor", "allocated_active_minor",
        "funding_state", "ledger_confirmed", "status", "currency",
    )
    return dict(zip(keys, row))


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------

def get_transaction_amount(env: LedgerEnv, transaction_id: uuid.UUID | str) -> int:
    """Header amount of a transaction (total debits, == total paid incl. fee)."""
    row = env.execute(
        "SELECT amount_minor FROM transactions WHERE id = %s",
        (_uuid(transaction_id),),
    ).fetchone()
    if row is None:
        raise LookupError("transaction not found (or not visible for owner)")
    return int(row[0])


def expenditure_reconciliation(env: LedgerEnv) -> dict[str, Any]:
    """Owner-level expenditure reconciliation totals (AT-06x groundwork).

    posted_expense_minor        ledger-confirmed expenditure
    purchase_allocated_minor    ledger-confirmed expenditure attributed to
                                purchases (never double counted)
    unallocated_expense_minor   ledger-confirmed expenditure with no purchase
    purchase_declared_minor     known purchase totals (NULL totals excluded)
    unreconciled_difference     declared minus allocated
    """
    row = env.execute(
        """
        SELECT owner_id, posted_expense_minor, purchase_allocated_minor,
               unallocated_expense_minor, purchase_declared_minor,
               unreconciled_difference_minor
        FROM expenditure_reconciliation
        WHERE owner_id = %s
        """,
        (str(env.owner_id),),
    ).fetchone()
    if row is None:
        raise LookupError("owner context not set or reconciliation unavailable")
    keys = (
        "owner_id", "posted_expense_minor", "purchase_allocated_minor",
        "unallocated_expense_minor", "purchase_declared_minor",
        "unreconciled_difference_minor",
    )
    return dict(zip(keys, row))
