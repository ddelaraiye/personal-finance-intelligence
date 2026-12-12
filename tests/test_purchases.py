"""Milestone 3 tests: purchase records, items, lifecycle (AT-040, AT-042,
AT-045, AT-046 and lifecycle integrity rules).

Runs against a fresh database (conftest) through the pfi_app role with RLS
owner context. Expected-failure attempts run inside savepoints (or are rolled
back explicitly) so the connection stays usable.
"""

from __future__ import annotations

import pytest
import psycopg

from app import purchases as P
from tests.purchase_helpers import post_expense


# ---------------------------------------------------------------------------
# AT-040: one purchase can contain multiple items
# ---------------------------------------------------------------------------

def test_at040_purchase_with_multiple_items(env, accounts):
    purchase = P.create_purchase(
        env, description="Market run", total_minor=5000,
        purchased_at="2026-12-10T08:00:00Z",
    )
    rice = P.add_item(env, purchase["purchase_id"], name="Rice", quantity=2,
                      unit="kg", amount_minor=3000)
    oil = P.add_item(env, purchase["purchase_id"], name="Groundnut oil",
                     amount_minor=2000)
    tomato = P.add_item(env, purchase["purchase_id"], name="Tomatoes")  # amount unknown

    items = P.items_for(env, purchase["purchase_id"])
    assert len(items) == 3
    assert {i["name"] for i in items} == {"Rice", "Groundnut oil", "Tomatoes"}
    assert rice["quantity"] == 2 and rice["unit"] == "kg"
    assert oil["amount_minor"] == 2000
    assert tomato["amount_minor"] is None

    # Itemisation is independent of ledger posting: nothing posted here.
    recon = P.funding_summary(env, purchase["purchase_id"])
    assert recon["item_detail_minor"] == 5000
    assert recon["allocated_active_minor"] == 0


def test_at040_item_amounts_cannot_exceed_known_total(env, accounts):
    """DB-level: itemised detail may be incomplete but never contradictory."""
    purchase = P.create_purchase(env, description="Total known", total_minor=1000)
    P.add_item(env, purchase["purchase_id"], name="Item A", amount_minor=700)
    second = P.add_item(env, purchase["purchase_id"], name="Item B", amount_minor=200)
    env.commit()  # persist the valid state; the violating attempt starts clean

    P.update_item(env, second["item_id"], amount_minor=400)
    # 700 + 400 = 1100 > 1000 -> rejected at commit by constraint trigger
    with pytest.raises(psycopg.errors.RaiseException, match="exceed its known total"):
        env.commit()
    env.rollback()

    # With total unknown (NULL) item amounts are unconstrained.
    open_purchase = P.create_purchase(env, description="Total unknown")
    P.add_item(env, open_purchase["purchase_id"], name="A", amount_minor=999_999)
    env.commit()  # no error


# ---------------------------------------------------------------------------
# AT-042: a purchase can be accounted for without behavioural metadata
# ---------------------------------------------------------------------------

def test_at042_purchase_without_behavioural_metadata(env, accounts):
    purchase = P.create_purchase(
        env, description="Banku lunch", total_minor=1500,
        purchased_at="2026-12-10T12:30:00Z",
    )
    tx_id = post_expense(env, accounts, 1500, description="Banku lunch")
    P.allocate_funding(env, purchase["purchase_id"], tx_id, 1500)
    completed = P.complete_purchase(env, purchase["purchase_id"])

    assert completed["status"] == "completed"
    assert len(P.observations_for(env, purchase_id=purchase["purchase_id"])) == 0
    recon = P.funding_summary(env, purchase["purchase_id"])
    assert recon["funding_state"] == "fully_funded"
    assert recon["ledger_confirmed"] is True
    env.commit()


def test_at042_observation_is_optional_and_never_blocks_accounting(env, accounts):
    """Adding observations later never affects purchase accounting validity."""
    purchase = P.create_purchase(env, description="Books", total_minor=4000)
    tx = post_expense(env, accounts, 4000)
    P.allocate_funding(env, purchase["purchase_id"], tx, 4000)
    P.record_observation(env, purchase_id=purchase["purchase_id"],
                         situation="Exam Period", state="Focused",
                         planned_status="yes")
    completed = P.complete_purchase(env, purchase["purchase_id"])
    assert completed["status"] == "completed"
    env.commit()


# ---------------------------------------------------------------------------
# Lifecycle: create / update / complete / cancel
# ---------------------------------------------------------------------------

def test_lifecycle_happy_path(env, accounts):
    purchase = P.create_purchase(env, description="Data bundle", total_minor=500)
    assert purchase["status"] == "draft"

    P.update_purchase(env, purchase["purchase_id"], total_minor=550,
                      notes="price went up")
    updated = P.get_purchase(env, purchase["purchase_id"])
    assert updated["total_minor"] == 550
    assert updated["notes"] == "price went up"

    P.complete_purchase(env, purchase["purchase_id"])
    assert P.get_purchase(env, purchase["purchase_id"])["status"] == "completed"


def test_lifecycle_transitions_are_forward_only(env, accounts):
    purchase = P.create_purchase(env, description="Snack", total_minor=200)
    P.complete_purchase(env, purchase["purchase_id"])
    env.commit()

    # completed -> draft is rejected by the lifecycle guard (statement time)
    with pytest.raises(psycopg.errors.RaiseException, match="forward only"):
        env.execute("UPDATE purchase_records SET status = 'draft' WHERE id = %s",
                    (purchase["purchase_id"],))
    env.rollback()
    assert P.get_purchase(env, purchase["purchase_id"])["status"] == "completed"


def test_cancelled_purchases_are_frozen(env, accounts):
    purchase = P.create_purchase(env, description="Mistake entry", total_minor=100)
    P.cancel_purchase(env, purchase["purchase_id"])
    env.commit()

    # Service path: the SQL function rejects before the row is touched.
    with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
        P.update_purchase(env, purchase["purchase_id"], notes="x")
    env.rollback()

    # Raw-SQL path: the guard trigger rejects the statement itself.
    with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
        env.execute("UPDATE purchase_records SET total_minor = 1 WHERE id = %s",
                    (purchase["purchase_id"],))
    env.rollback()

    # complete_purchase refuses a cancelled purchase.
    with pytest.raises(psycopg.errors.RaiseException, match="cannot be completed"):
        P.complete_purchase(env, purchase["purchase_id"])
    env.rollback()

    assert P.get_purchase(env, purchase["purchase_id"])["status"] == "cancelled"


def test_cannot_cancel_purchase_with_active_allocations(env, accounts):
    purchase = P.create_purchase(env, description="Funded purchase", total_minor=900)
    tx = post_expense(env, accounts, 900)
    P.allocate_funding(env, purchase["purchase_id"], tx, 900)
    env.commit()  # make the funded purchase durable before attempting cancel

    with pytest.raises(psycopg.errors.RaiseException, match="release them before cancelling"):
        P.cancel_purchase(env, purchase["purchase_id"])
    env.rollback()  # discards only the failed attempt

    # Release first, then cancel succeeds.
    P.release_funding(env, purchase["purchase_id"], tx, "cancelled in error")
    P.cancel_purchase(env, purchase["purchase_id"])
    assert P.get_purchase(env, purchase["purchase_id"])["status"] == "cancelled"
    env.commit()


def test_incomplete_historical_purchase_is_valid_and_distinguishable(env, accounts):
    """A historical purchase with no confirmed ledger funding works, and is
    distinguishable from ledger-confirmed purchases via the reconciliation."""
    purchase = P.create_purchase(
        env, description="Old market purchase (memory only)",
        purchased_at="2026-11-02T17:00:00Z", total_minor=3000,
    )
    P.complete_purchase(env, purchase["purchase_id"])
    recon = P.funding_summary(env, purchase["purchase_id"])
    assert recon["funding_state"] == "unfunded"
    assert recon["ledger_confirmed"] is False

    # A ledger-confirmed purchase in the same ledger looks different.
    confirmed = P.create_purchase(env, description="Today's purchase", total_minor=500)
    tx = post_expense(env, accounts, 500)
    P.allocate_funding(env, confirmed["purchase_id"], tx, 500)
    env.commit()

    confirmed_row = P.funding_summary(env, confirmed["purchase_id"])
    assert confirmed_row["ledger_confirmed"] is True

    totals = P.expenditure_reconciliation(env)
    # declared: 3000 + 500; allocated: 500 -> unreconciled difference 3000
    assert totals["purchase_declared_minor"] == 3500
    assert totals["purchase_allocated_minor"] == 500
    assert totals["unreconciled_difference_minor"] == 3000


# ---------------------------------------------------------------------------
# AT-045: expected and actual duration recorded independently
# ---------------------------------------------------------------------------

def test_at045_expected_and_actual_duration_independent(env, accounts):
    purchase = P.create_purchase(env, description="Cooking gas", total_minor=6000)
    item = P.add_item(env, purchase["purchase_id"], name="Gas refill")

    # expected only
    obs_expected = P.record_observation(
        env, purchase_item_id=item["item_id"],
        expected_duration_days=30,
    )
    assert obs_expected["expected_duration_days"] == 30
    assert obs_expected["actual_duration_days"] is None

    # actual only (different observation)
    obs_actual = P.record_observation(
        env, purchase_item_id=item["item_id"],
        actual_duration_days=22.5,
    )
    assert obs_actual["actual_duration_days"] == 22.5
    assert obs_actual["expected_duration_days"] is None

    # both together
    obs_both = P.record_observation(
        env, purchase_id=purchase["purchase_id"],
        expected_duration_days=14, actual_duration_days=10,
    )
    assert obs_both["expected_duration_days"] == 14
    assert obs_both["actual_duration_days"] == 10

    # purchase-level observations include the item-level ones
    all_obs = P.observations_for(env, purchase_id=purchase["purchase_id"])
    assert len(all_obs) == 3
    env.commit()


def test_at045_negative_durations_rejected_at_database(env, accounts):
    purchase = P.create_purchase(env, description="X")
    item = P.add_item(env, purchase["purchase_id"], name="Y")
    with pytest.raises(psycopg.errors.CheckViolation, match="expected_duration_days"):
        P.record_observation(env, purchase_item_id=item["item_id"],
                             expected_duration_days=-1)
    env.rollback()


# ---------------------------------------------------------------------------
# AT-046: utility score constrained to 1-5 when present
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("score", [1, 5])
def test_at046_utility_boundary_values_accepted(env, accounts, score):
    purchase = P.create_purchase(env, description="Boundary utility")
    obs = P.record_observation(env, purchase_id=purchase["purchase_id"],
                               utility_score=score)
    assert obs["utility_score"] == score
    env.commit()


@pytest.mark.parametrize("score", [0, 6])
def test_at046_utility_out_of_range_rejected(env, accounts, score):
    purchase = P.create_purchase(env, description="Bad utility")
    with pytest.raises(Exception):  # service guard or database CHECK
        P.record_observation(env, purchase_id=purchase["purchase_id"],
                             utility_score=score)
    env.rollback()


def test_at046_utility_is_optional(env, accounts):
    purchase = P.create_purchase(env, description="No utility")
    obs = P.record_observation(env, purchase_id=purchase["purchase_id"],
                               situation="Low Cash Period")
    assert obs["utility_score"] is None
    env.commit()


def test_at046_database_check_rejects_utility_out_of_range_directly(env, accounts):
    """Bypass the service: the database CHECK is authoritative (immediate)."""
    purchase = P.create_purchase(env, description="Direct insert")
    P.record_observation(env, purchase_id=purchase["purchase_id"], utility_score=3)
    env.commit()

    with pytest.raises(psycopg.errors.CheckViolation, match="utility_score"):
        env.execute(
            "UPDATE behavior_observations SET utility_score = 7 WHERE purchase_id = %s",
            (purchase["purchase_id"],),
        )
    env.rollback()


# ---------------------------------------------------------------------------
# Purchase idempotency
# ---------------------------------------------------------------------------

def test_purchase_source_key_is_idempotent(env, accounts):
    first = P.create_purchase(env, description="Retryable", total_minor=100,
                              source_key="purchases/2026-12-13/001")
    second = P.create_purchase(env, description="Retryable", total_minor=100,
                               source_key="purchases/2026-12-13/001")
    assert first["purchase_id"] == second["purchase_id"]
    assert len(P.list_purchases(env)) == 1
    env.commit()
