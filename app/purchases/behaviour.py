"""Behavioural observation services (Milestone 3).

Behavioural metadata is OPTIONAL enrichment: a purchase can be accounted for
without any observation (AT-042), and observations never determine accounting
validity (DATA_MODEL section 3). The database enforces value domains
(planned_status, utility 1-5, regret 1-5) and the target requirement (a
purchase or a purchase item must be referenced).
"""

from __future__ import annotations

import uuid
from typing import Any, Sequence

from app.ledger import LedgerEnv

_PLANNED_STATUSES = ("yes", "no", "unknown")

_OBSERVATION_SELECT = """
SELECT id, owner_id, purchase_id, purchase_item_id, situation, state,
       planned_status, expected_duration_days, actual_duration_days,
       utility_score, solved_future_problem, regret_score, observed_at, notes
FROM behavior_observations
WHERE owner_id = %s AND id = %s
"""


def _observation_from_row(row: Sequence[Any]) -> dict[str, Any]:
    keys = (
        "observation_id", "owner_id", "purchase_id", "purchase_item_id",
        "situation", "state", "planned_status", "expected_duration_days",
        "actual_duration_days", "utility_score", "solved_future_problem",
        "regret_score", "observed_at", "notes",
    )
    return dict(zip(keys, row))


def record_observation(
    env: LedgerEnv,
    *,
    purchase_id: uuid.UUID | str | None = None,
    purchase_item_id: uuid.UUID | str | None = None,
    situation: str | None = None,
    state: str | None = None,
    planned_status: str | None = None,
    expected_duration_days: float | None = None,
    actual_duration_days: float | None = None,
    utility_score: int | None = None,
    solved_future_problem: bool | None = None,
    regret_score: int | None = None,
    observed_at: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Record an optional behavioural observation against a purchase or item.

    Expected and actual duration are independent: either may be recorded alone
    (AT-045). utility_score, when present, must be 1-5 (AT-046, database CHECK).
    """
    if purchase_id is None and purchase_item_id is None:
        raise ValueError("an observation must reference a purchase or a purchase item")
    if planned_status is not None and planned_status not in _PLANNED_STATUSES:
        raise ValueError(f"planned_status must be one of {_PLANNED_STATUSES}")
    if utility_score is not None and not 1 <= utility_score <= 5:
        raise ValueError("utility_score must be between 1 and 5")
    if regret_score is not None and not 1 <= regret_score <= 5:
        raise ValueError("regret_score must be between 1 and 5")

    observation_id = env.execute(
        """
        INSERT INTO behavior_observations (
            owner_id, purchase_id, purchase_item_id, situation, state,
            planned_status, expected_duration_days, actual_duration_days,
            utility_score, solved_future_problem, regret_score,
            observed_at, notes
        ) VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            COALESCE(%s::timestamptz, now()), %s
        )
        RETURNING id
        """,
        (
            str(env.owner_id),
            str(purchase_id) if purchase_id else None,
            str(purchase_item_id) if purchase_item_id else None,
            situation,
            state,
            planned_status,
            expected_duration_days,
            actual_duration_days,
            utility_score,
            solved_future_problem,
            regret_score,
            observed_at,
            notes,
        ),
    ).fetchone()[0]
    return get_observation(env, observation_id)


def get_observation(env: LedgerEnv, observation_id: uuid.UUID | str) -> dict[str, Any]:
    row = env.execute(_OBSERVATION_SELECT, (str(env.owner_id), str(observation_id))).fetchone()
    if row is None:
        raise LookupError("observation not found (or not visible for owner)")
    return _observation_from_row(row)


def observations_for(
    env: LedgerEnv,
    *,
    purchase_id: uuid.UUID | str | None = None,
    purchase_item_id: uuid.UUID | str | None = None,
) -> list[dict[str, Any]]:
    """List observations for a purchase (purchase-level + item-level)."""
    if purchase_id is not None:
        sql = _OBSERVATION_SELECT.replace(
            "WHERE owner_id = %s AND id = %s",
            "WHERE owner_id = %s AND (purchase_id = %s OR purchase_item_id IN "
            "(SELECT id FROM purchase_items WHERE owner_id = %s AND purchase_id = %s))",
        ) + " ORDER BY observed_at, id"
        params = (
            str(env.owner_id), str(purchase_id), str(env.owner_id), str(purchase_id),
        )
    elif purchase_item_id is not None:
        sql = _OBSERVATION_SELECT.replace(
            "WHERE owner_id = %s AND id = %s",
            "WHERE owner_id = %s AND purchase_item_id = %s",
        ) + " ORDER BY observed_at, id"
        params = (str(env.owner_id), str(purchase_item_id))
    else:
        raise ValueError("purchase_id or purchase_item_id is required")
    rows = env.execute(sql, params).fetchall()
    return [_observation_from_row(r) for r in rows]
