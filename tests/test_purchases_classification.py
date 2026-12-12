"""Milestone 3 tests: classification dimensions, provenance, behavioural
observations and ownership/RLS (AT-043, AT-044 and M3 provenance rules).

Classification dimensions stay independent: accounting, nutritional and
behavioral_function are separate label namespaces (DATA_MODEL section 4),
with assignment provenance distinguishing user-confirmed classifications
from system-generated suggestions.
"""

from __future__ import annotations

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from app import purchases as P
from app.ledger import LedgerEnv, create_financial_account
from tests.purchase_helpers import post_expense


# ---------------------------------------------------------------------------
# AT-043: multiple nutritional AND multiple behavioural-function labels
# ---------------------------------------------------------------------------

def test_at043_item_with_multiple_labels_per_dimension(env):
    P.seed_default_labels(env)
    purchase = P.create_purchase(env, description="Waakye plate", total_minor=2500)
    item = P.add_item(env, purchase["purchase_id"], name="Waakye with egg")

    P.assign_item_labels(env, item["item_id"], [
        ("nutritional", "Carbohydrates"),
        ("nutritional", "Protein"),
        ("behavioral_function", "Convenience"),
        ("behavioral_function", "Leak Risk"),
    ])

    rows = P.classifications_for(env, item["item_id"])
    nutritional = {r["name"] for r in rows if r["dimension"] == "nutritional"}
    behavioural = {r["name"] for r in rows if r["dimension"] == "behavioral_function"}
    assert nutritional == {"Carbohydrates", "Protein"}
    assert behavioural == {"Convenience", "Leak Risk"}
    env.commit()


def test_at043_multiple_items_independent_classifications(env):
    P.seed_default_labels(env)
    purchase = P.create_purchase(env, description="Groceries")
    rice = P.add_item(env, purchase["purchase_id"], name="Rice")
    soap = P.add_item(env, purchase["purchase_id"], name="Soap")

    P.assign_item_labels(env, rice["item_id"], [("nutritional", "Carbohydrates")])
    P.assign_item_labels(env, soap["item_id"], [("behavioral_function", "Stabilizer")])

    assert {r["name"] for r in P.classifications_for(env, rice["item_id"])} == {"Carbohydrates"}
    assert {r["name"] for r in P.classifications_for(env, soap["item_id"])} == {"Stabilizer"}
    env.commit()


def test_at043_assign_is_idempotent_per_label(env):
    P.seed_default_labels(env)
    purchase = P.create_purchase(env, description="P")
    item = P.add_item(env, purchase["purchase_id"], name="X")
    label = ("nutritional", "Sugar")
    P.assign_item_labels(env, item["item_id"], [label])
    P.assign_item_labels(env, item["item_id"], [label])
    rows = P.classifications_for(env, item["item_id"])
    assert len(rows) == 1
    env.commit()


# ---------------------------------------------------------------------------
# AT-044: the three dimensions remain distinct
# ---------------------------------------------------------------------------

def test_at044_three_dimensions_coexist_on_one_item(env):
    """The same item can carry an accounting, a nutritional and a behavioural
    label at the same time, stored as independent rows."""
    P.seed_default_labels(env)
    purchase = P.create_purchase(env, description="Lunch")
    item = P.add_item(env, purchase["purchase_id"], name="Jollof")

    P.assign_item_labels(env, item["item_id"], [
        ("accounting", "Food"),
        ("nutritional", "Carbohydrates"),
        ("behavioral_function", "Convenience"),
    ])

    rows = P.classifications_for(env, item["item_id"])
    by_dimension = {r["dimension"]: r["name"] for r in rows}
    assert by_dimension == {
        "accounting": "Food",
        "nutritional": "Carbohydrates",
        "behavioral_function": "Convenience",
    }
    assert len({r["label_id"] for r in rows}) == 3  # three distinct labels
    env.commit()


def test_at044_same_name_allowed_across_dimensions_but_not_within(env):
    P.seed_default_labels(env)
    # Same name in a different dimension is a different label.
    health_food = P.create_label(env, "nutritional", "Health")
    health_fn = P.create_label(env, "behavioral_function", "Health")
    assert health_food["label_id"] != health_fn["label_id"]

    # The same name twice in one dimension collides at the database.
    with pytest.raises(psycopg.errors.UniqueViolation):
        P.create_label(env, "nutritional", "Health")
    env.rollback()
    env.commit()


def test_at044_accounting_labels_are_independent_of_transaction_categories(env, accounts):
    """Item-level accounting labels never touch the ledger's
    transaction_categories or posted transactions."""
    P.seed_default_labels(env)
    purchase = P.create_purchase(env, description="Taxi", total_minor=1200)
    item = P.add_item(env, purchase["purchase_id"], name="Taxi fare")
    P.assign_item_labels(env, item["item_id"], [("accounting", "Transport")])

    tx = post_expense(env, accounts, 1200, description="Taxi")
    P.allocate_funding(env, purchase["purchase_id"], tx, 1200)
    env.commit()

    from app.ledger import get_transaction
    assert get_transaction(env.conn, tx)["category_id"] is None  # untouched
    rows = P.classifications_for(env, item["item_id"])
    assert rows[0]["dimension"] == "accounting"


def test_at044_default_label_sets_seeded_per_dimension(env):
    P.seed_default_labels(env)
    P.seed_default_labels(env)  # idempotent
    rows = P.labels_for(env)
    dims = {}
    for r in rows:
        dims.setdefault(r["dimension"], set()).add(r["name"])
    assert "Food" in dims["accounting"]
    assert {"Carbohydrates", "Protein", "Mixed Meal"} <= dims["nutritional"]
    assert {"Stabilizer", "Convenience", "Leak Risk", "Buffer",
            "Performance", "Social"} <= dims["behavioral_function"]
    assert all(r["is_system"] for r in rows)
    env.commit()


# ---------------------------------------------------------------------------
# Provenance: user-confirmed vs system-generated
# ---------------------------------------------------------------------------

def test_provenance_system_suggestion_is_not_user_confirmed(env):
    P.seed_default_labels(env)
    purchase = P.create_purchase(env, description="P")
    item = P.add_item(env, purchase["purchase_id"], name="X")

    P.assign_item_labels(env, item["item_id"], [("nutritional", "Snack")],
                         assigned_by="system", confidence=0.7)
    row = P.classifications_for(env, item["item_id"])[0]
    assert row["assigned_by"] == "system"
    assert row["confirmed_by_user"] is False
    assert row["confirmed_at"] is None
    assert float(row["confidence"]) == pytest.approx(0.7)

    # Explicit confirmation turns it into user-confirmed fact.
    confirmed = P.confirm_item_label(env, item["item_id"], ("nutritional", "Snack"))
    assert confirmed["assigned_by"] == "system"  # origin is preserved
    assert confirmed["confirmed_by_user"] is True
    assert confirmed["confirmed_at"] is not None
    env.commit()


def test_provenance_user_assignment_is_confirmed_immediately(env):
    P.seed_default_labels(env)
    purchase = P.create_purchase(env, description="P")
    item = P.add_item(env, purchase["purchase_id"], name="X")
    P.assign_item_labels(env, item["item_id"], [("behavioral_function", "Buffer")],
                         assigned_by="user")
    row = P.classifications_for(env, item["item_id"])[0]
    assert row["assigned_by"] == "user"
    assert row["confirmed_by_user"] is True
    assert row["confirmed_at"] is not None  # confirmed at creation, not only via confirm
    env.commit()


def test_provenance_invalid_assigned_by_rejected(env):
    P.seed_default_labels(env)
    purchase = P.create_purchase(env, description="P")
    item = P.add_item(env, purchase["purchase_id"], name="X")
    with pytest.raises(ValueError):
        P.assign_item_labels(env, item["item_id"], [("accounting", "Food")],
                             assigned_by="ai")
    env.rollback()


def test_provenance_confirm_requires_existing_classification(env):
    P.seed_default_labels(env)
    purchase = P.create_purchase(env, description="P")
    item = P.add_item(env, purchase["purchase_id"], name="X")
    with pytest.raises(psycopg.errors.RaiseException, match="not found"):
        P.confirm_item_label(env, item["item_id"], ("accounting", "Food"))
    env.rollback()


# ---------------------------------------------------------------------------
# Behavioural observation targeting and domains
# ---------------------------------------------------------------------------

def test_observation_requires_purchase_or_item(env):
    with pytest.raises(ValueError, match="purchase or a purchase item"):
        P.record_observation(env, situation="no target")
    env.rollback()


def test_observation_planned_status_domain(env, accounts):
    purchase = P.create_purchase(env, description="P")
    for status in ("yes", "no", "unknown"):
        P.record_observation(env, purchase_id=purchase["purchase_id"],
                             planned_status=status)
    with pytest.raises(ValueError, match="planned_status"):
        P.record_observation(env, purchase_id=purchase["purchase_id"],
                             planned_status="maybe")
    env.rollback()


def test_observation_situation_and_state_are_free_form(env, accounts):
    purchase = P.create_purchase(env, description="P")
    obs = P.record_observation(
        env, purchase_id=purchase["purchase_id"],
        situation="Exam Period", state="Tired",
        planned_status="no", regret_score=3, solved_future_problem=False,
    )
    assert obs["situation"] == "Exam Period"
    assert obs["state"] == "Tired"
    assert obs["regret_score"] == 3
    assert obs["solved_future_problem"] is False
    env.commit()


# ---------------------------------------------------------------------------
# Ownership and RLS (same policy as M1/M2, now over M3 tables)
# ---------------------------------------------------------------------------

def _make_other_owner(test_db_dsn) -> LedgerEnv:
    conn = psycopg.connect(make_conninfo(test_db_dsn, user="pfi_app"))
    other = LedgerEnv.create_fresh_owner(conn, "Other Owner")
    conn.execute("SELECT seed_default_chart_of_accounts(%s)", (str(other.owner_id),))
    return other


def test_owner_cannot_see_or_modify_anothers_purchases(env, test_db_dsn):
    purchase = P.create_purchase(env, description="Secret purchase", total_minor=100)
    item = P.add_item(env, purchase["purchase_id"], name="Secret item")
    env.commit()

    other = _make_other_owner(test_db_dsn)
    # Reads fail closed.
    with pytest.raises(LookupError):
        P.get_purchase(other, purchase["purchase_id"])
    with pytest.raises(LookupError):
        P.get_item(other, item["item_id"])
    assert P.list_purchases(other) == []

    # A direct id-based UPDATE hits no rows under RLS.
    result = other.execute(
        "UPDATE purchase_records SET total_minor = 1 WHERE id = %s",
        (str(purchase["purchase_id"]),),
    )
    assert result.rowcount == 0
    other.rollback()
    other.conn.close()


def test_cross_owner_funding_is_impossible(env, test_db_dsn):
    """A purchase of owner A cannot be funded by a transaction of owner B:
    RLS hides the transaction and the composite FK blocks the pairing."""
    purchase = P.create_purchase(env, description="A's purchase")
    env.commit()

    other = _make_other_owner(test_db_dsn)
    other_tx = post_expense(other, _other_accounts(other), 500)
    other.commit()

    # The transaction of owner B is invisible to owner A.
    with pytest.raises(psycopg.errors.RaiseException, match="not found for owner"):
        P.allocate_funding(env, purchase["purchase_id"], other_tx, 500)
    env.rollback()

    # And vice versa (purchase invisible to owner B).
    with pytest.raises(psycopg.errors.RaiseException, match="not found for owner"):
        P.allocate_funding(other, purchase["purchase_id"], other_tx, 500)
    other.rollback()
    other.conn.close()


def test_cross_owner_item_classification_is_impossible(env, test_db_dsn):
    P.seed_default_labels(env)
    purchase = P.create_purchase(env, description="A's purchase")
    item = P.add_item(env, purchase["purchase_id"], name="A's item")
    env.commit()

    other = _make_other_owner(test_db_dsn)
    other.execute("SELECT seed_default_classification_labels(%s)", (str(other.owner_id),))
    other_label = other.execute(
        "SELECT id FROM classification_labels WHERE dimension='accounting' AND name='Food'"
    ).fetchone()[0]

    # Owner B cannot classify owner A's item with owner B's label.
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        other.execute(
            """
            INSERT INTO item_classifications (
                owner_id, purchase_item_id, classification_label_id, assigned_by
            ) VALUES (%s, %s, %s, 'user')
            """,
            (str(other.owner_id), str(item["item_id"]), str(other_label)),
        )
    other.rollback()
    other.conn.close()


def test_observations_are_owner_isolated(env, test_db_dsn):
    purchase = P.create_purchase(env, description="A's purchase")
    P.record_observation(env, purchase_id=purchase["purchase_id"],
                         situation="Normal Week")
    env.commit()

    other = _make_other_owner(test_db_dsn)
    assert other.execute(
        "SELECT COUNT(*) FROM behavior_observations WHERE purchase_id = %s",
        (str(purchase["purchase_id"]),),
    ).fetchone()[0] == 0
    other.rollback()
    other.conn.close()


def test_unset_owner_context_fails_closed(test_db_dsn):
    """No owner context: no purchase rows are visible (fail closed)."""
    conn = psycopg.connect(make_conninfo(test_db_dsn, user="pfi_app"))
    count = conn.execute("SELECT COUNT(*) FROM purchase_records").fetchone()[0]
    assert count == 0
    rec = conn.execute("SELECT COUNT(*) FROM purchase_reconciliation").fetchone()[0]
    assert rec == 0
    conn.rollback()
    conn.close()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _other_accounts(env) -> dict:
    """Minimal accounts bundle for posting expenses on another owner."""
    misc_id = env.execute(
        "SELECT id FROM ledger_accounts WHERE code='5990' AND owner_id=%s",
        (str(env.owner_id),),
    ).fetchone()[0]
    wallet = create_financial_account(env.conn, env.owner_id, "Other Wallet",
                                      "MTN", "mobile_money")
    return {"misc_expense": {"id": misc_id}, "wallet1": wallet}
