"""Classification services (Milestone 3).

Three independent dimensions are maintained (BEHAVIORAL_INTELLIGENCE section 3,
DATA_MODEL section 4 — never merged into one category column):
- accounting           what kind of expense is this (food, transport, ...)
- nutritional          what is the item physically/nutritionally
- behavioral_function  what role does the purchase play in the user's system

Provenance distinguishes user-confirmed classifications from system-generated
suggestions: assigned_by ('user'/'system'/'import'), confirmed_by_user and
confirmed_at (migration 003). Deliberately no elaborate versioning.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any, Sequence

from app.ledger import LedgerEnv

DIMENSIONS = ("accounting", "nutritional", "behavioral_function")

_LABEL_SELECT = """
SELECT id, owner_id, dimension, name, description, is_system, created_at
FROM classification_labels
WHERE owner_id = %s AND id = %s
"""


def _label_from_row(row: Sequence[Any]) -> dict[str, Any]:
    keys = ("label_id", "owner_id", "dimension", "name", "description",
            "is_system", "created_at")
    return dict(zip(keys, row))


def seed_default_labels(env: LedgerEnv) -> None:
    """Seed the default system label set for all three dimensions (idempotent)."""
    env.execute(
        "SELECT seed_default_classification_labels(%s)",
        (str(env.owner_id),),
    )


def create_label(
    env: LedgerEnv,
    dimension: str,
    name: str,
    *,
    description: str | None = None,
    is_system: bool = False,
) -> dict[str, Any]:
    if dimension not in DIMENSIONS:
        raise ValueError(f"dimension must be one of {DIMENSIONS}")
    if not name or not name.strip():
        raise ValueError("label name must not be empty")
    label_id = env.execute(
        """
        INSERT INTO classification_labels (owner_id, dimension, name, description, is_system)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (str(env.owner_id), dimension, name.strip(), description, is_system),
    ).fetchone()[0]
    return get_label(env, label_id)


def get_label(env: LedgerEnv, label_id: uuid.UUID | str) -> dict[str, Any]:
    row = env.execute(_LABEL_SELECT, (str(env.owner_id), str(label_id))).fetchone()
    if row is None:
        raise LookupError("classification label not found (or not visible for owner)")
    return _label_from_row(row)


def find_label(
    env: LedgerEnv,
    dimension: str,
    name: str,
) -> dict[str, Any]:
    row = env.execute(
        "SELECT id, owner_id, dimension, name, description, is_system, created_at "
        "FROM classification_labels WHERE owner_id = %s AND dimension = %s AND name = %s",
        (str(env.owner_id), dimension, name),
    ).fetchone()
    if row is None:
        raise LookupError(f"label {name!r} not found in dimension {dimension!r}")
    return _label_from_row(row)


def labels_for(
    env: LedgerEnv,
    dimension: str | None = None,
) -> list[dict[str, Any]]:
    if dimension is not None and dimension not in DIMENSIONS:
        raise ValueError(f"dimension must be one of {DIMENSIONS}")
    sql = _LABEL_SELECT.replace(
        "WHERE owner_id = %s AND id = %s",
        "WHERE owner_id = %s" + (" AND dimension = %s" if dimension else ""),
    ) + " ORDER BY dimension, name"
    params: tuple = (str(env.owner_id), dimension) if dimension else (str(env.owner_id),)
    rows = env.execute(sql, params).fetchall()
    return [_label_from_row(r) for r in rows]


def _resolve_label(
    env: LedgerEnv,
    label: uuid.UUID | str | tuple[str, str] | dict[str, Any],
) -> str:
    """Accept a label id, a (dimension, name) pair, or a label dict."""
    if isinstance(label, dict):
        return str(label["label_id"])
    if isinstance(label, (tuple, list)):
        return str(find_label(env, label[0], label[1])["label_id"])
    return str(label)


_CLASSIFICATION_SELECT = """
SELECT ic.purchase_item_id, ic.classification_label_id, l.dimension, l.name,
       ic.confidence, ic.assigned_by, ic.confirmed_by_user, ic.confirmed_at,
       ic.created_at
FROM item_classifications ic
JOIN classification_labels l
  ON l.owner_id = ic.owner_id AND l.id = ic.classification_label_id
WHERE ic.owner_id = %s AND ic.purchase_item_id = %s
"""


def _classification_from_row(row: Sequence[Any]) -> dict[str, Any]:
    keys = (
        "item_id", "label_id", "dimension", "name", "confidence",
        "assigned_by", "confirmed_by_user", "confirmed_at", "created_at",
    )
    return dict(zip(keys, row))


def assign_item_labels(
    env: LedgerEnv,
    item_id: uuid.UUID | str,
    labels: Sequence[uuid.UUID | str | tuple[str, str] | dict[str, Any]],
    *,
    assigned_by: str = "user",
    confidence: float | Decimal | None = None,
) -> list[dict[str, Any]]:
    """Assign one or more labels to an item (idempotent per label).

    Provenance is recorded at the database: user assignments are stored as
    user-confirmed; system suggestions stay unconfirmed until the user
    explicitly confirms them (confirm_item_classification).
    """
    if assigned_by not in ("user", "system", "import"):
        raise ValueError("assigned_by must be user, system or import")
    for label in labels:
        label_id = _resolve_label(env, label)
        env.execute(
            "SELECT assign_item_classification(%s, %s, %s, %s, %s::numeric)",
            (str(env.owner_id), str(item_id), label_id, assigned_by, confidence),
        )
    return classifications_for(env, item_id)


def confirm_item_label(
    env: LedgerEnv,
    item_id: uuid.UUID | str,
    label: uuid.UUID | str | tuple[str, str] | dict[str, Any],
) -> dict[str, Any]:
    """Explicitly confirm a classification (turns a suggestion into user fact)."""
    label_id = _resolve_label(env, label)
    env.execute(
        "SELECT confirm_item_classification(%s, %s, %s)",
        (str(env.owner_id), str(item_id), label_id),
    )
    rows = classifications_for(env, item_id)
    for c in rows:
        if str(c["label_id"]) == label_id:
            return c
    raise LookupError("classification vanished after confirm")


def classifications_for(env: LedgerEnv, item_id: uuid.UUID | str) -> list[dict[str, Any]]:
    rows = env.execute(
        _CLASSIFICATION_SELECT + " ORDER BY l.dimension, l.name",
        (str(env.owner_id), str(item_id)),
    ).fetchall()
    return [_classification_from_row(r) for r in rows]
