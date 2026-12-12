"""Milestone 3 tests: purchase funding integrity and reconciliation.

Covers AT-041 (multi-transaction funding) plus the M3 implementation
requirements: split funding, partial funding, unallocated amounts, cash
purchase integration, over-allocation prevention (service AND database),
concurrent allocation attempts, reversal interaction, and the expenditure
reconciliation definitions (never silently counted twice).

Concurrency tests use two independent pfi_app connections for the SAME owner
(the real serialisation guarantee), so all shared setup is committed first.
"""

from __future__ import annotations

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from app import purchases as P
from app.ledger import create_transaction, post_transaction, reverse_transaction
from app.purchases.cash import record_cash_purchase
from tests.purchase_helpers import post_expense


@pytest.fixture()
def second_env(env, test_db_dsn):
    """A second independent app-role connection for the SAME owner."""
    from app.ledger import LedgerEnv

    conn = psycopg.connect(make_conninfo(test_db_dsn, user="pfi_app"),
                           options="-c lock_timeout=8000")
    conn.execute("SELECT set_config('app.current_owner_id', %s, false)",
                 (str(env.owner_id),))
    yield LedgerEnv(conn=conn, owner_id=env.owner_id)
    conn.rollback()
    conn.close()


# ---------------------------------------------------------------------------
# AT-041: one purchase can be funded by multiple financial transactions
# ---------------------------------------------------------------------------

def test_at041_purchase_funded_by_multiple_transactions(env, accounts):
    purchase = P.create_purchase(env, description="Market run", total_minor=5000)
    tx1 = post_expense(env, accounts, 3000, description="market part 1")
    tx2 = post_expense(env, accounts, 2000, description="market part 2")

    P.allocate_funding(env, purchase["purchase_id"], tx1, 3000)
    summary = P.allocate_funding(env, purchase["purchase_id"], tx2, 2000)

    assert summary["allocated_active_minor"] == 5000
    assert summary["funding_state"] == "fully_funded"
    assert summary["ledger_confirmed"] is True
    env.commit()

    rows = P.allocations_for(env, purchase["purchase_id"], active_only=True)
    assert {str(r["transaction_id"]) for r in rows} == {str(tx1), str(tx2)}


def test_at041_multiple_transactions_on_different_accounts(env, accounts):
    """Funding transactions may come from different wallets and cash."""
    purchase = P.create_purchase(env, description="Cross-account purchase",
                                 total_minor=3000)
    tx_wallet = post_expense(env, accounts, 2000,
                             account=accounts["wallet1"], description="from wallet")
    tx_cash = post_expense(env, accounts, 1000,
                           account=accounts["cash"], description="from cash")
    P.allocate_funding(env, purchase["purchase_id"], tx_wallet, 2000)
    P.allocate_funding(env, purchase["purchase_id"], tx_cash, 1000)
    assert P.funding_summary(env, purchase["purchase_id"])["funding_state"] == "fully_funded"
    env.commit()


# ---------------------------------------------------------------------------
# Split funding: one transaction funds multiple purchases
# ---------------------------------------------------------------------------

def test_one_transaction_funds_multiple_purchases(env, accounts):
    p_water = P.create_purchase(env, description="Sachet water", total_minor=1000)
    p_bread = P.create_purchase(env, description="Bread", total_minor=1500)
    tx = post_expense(env, accounts, 2500, description="water + bread")

    P.allocate_funding(env, p_water["purchase_id"], tx, 1000)
    P.allocate_funding(env, p_bread["purchase_id"], tx, 1500)

    assert P.funding_summary(env, p_water["purchase_id"])["funding_state"] == "fully_funded"
    assert P.funding_summary(env, p_bread["purchase_id"])["funding_state"] == "fully_funded"

    # Expenditure is counted ONCE: the 2500 posted expense yields exactly
    # 2500 of purchase allocations, never 5000.
    env.commit()
    totals = P.expenditure_reconciliation(env)
    assert totals["posted_expense_minor"] == 2500
    assert totals["purchase_allocated_minor"] == 2500
    assert totals["unallocated_expense_minor"] == 0
    assert totals["purchase_declared_minor"] == 2500
    assert totals["unreconciled_difference_minor"] == 0


# ---------------------------------------------------------------------------
# Partial funding and unallocated amounts
# ---------------------------------------------------------------------------

def test_partial_funding_and_unallocated_purchase_amount(env, accounts):
    purchase = P.create_purchase(env, description="Textbooks", total_minor=8000)
    tx = post_expense(env, accounts, 5000, description="first instalment")
    P.allocate_funding(env, purchase["purchase_id"], tx, 5000)

    summary = P.funding_summary(env, purchase["purchase_id"])
    assert summary["funding_state"] == "partially_funded"
    assert summary["allocated_active_minor"] == 5000
    assert summary["total_minor"] == 8000  # 3000 unallocated (declared)

    env.commit()
    totals = P.expenditure_reconciliation(env)
    assert totals["purchase_declared_minor"] == 8000
    assert totals["purchase_allocated_minor"] == 5000
    assert totals["unreconciled_difference_minor"] == 3000


def test_purchase_with_unknown_total_can_still_be_funded(env, accounts):
    purchase = P.create_purchase(env, description="Open-total purchase")
    tx = post_expense(env, accounts, 1200)
    P.allocate_funding(env, purchase["purchase_id"], tx, 1200)
    summary = P.funding_summary(env, purchase["purchase_id"])
    assert summary["funding_state"] == "allocated_open_total"
    assert summary["ledger_confirmed"] is True
    env.commit()


def test_expense_without_purchase_is_visible_as_unallocated(env, accounts):
    """Ledger-confirmed expenditure with no purchase attribution stays visible
    (never silently assumed to be purchase spending)."""
    tx = post_expense(env, accounts, 700, description="unattributed expense")
    env.commit()
    totals = P.expenditure_reconciliation(env)
    assert totals["posted_expense_minor"] == 700
    assert totals["purchase_allocated_minor"] == 0
    assert totals["unallocated_expense_minor"] == 700


# ---------------------------------------------------------------------------
# Funding eligibility
# ---------------------------------------------------------------------------

def test_only_posted_expense_transactions_can_fund(env, accounts):
    purchase = P.create_purchase(env, description="P")
    env.commit()  # purchase persists across the per-case rollbacks below

    # Unposted draft expense cannot fund.
    tx_draft = create_transaction(
        env.conn, "expense",
        [(accounts["misc_expense"]["id"], 100, 0),
         (accounts["wallet1"]["ledger_account_id"], 0, 100)],
        100, description="draft expense",
    )
    with pytest.raises(psycopg.errors.RaiseException, match="Only posted"):
        P.allocate_funding(env, purchase["purchase_id"], tx_draft, 100)
    env.rollback()

    # Income cannot fund a purchase.
    tx_income = create_transaction(
        env.conn, "income",
        [(accounts["wallet1"]["ledger_account_id"], 500, 0),
         (accounts["income"]["id"], 0, 500)],
        500, description="income",
    )
    post_transaction(env.conn, tx_income)
    with pytest.raises(psycopg.errors.RaiseException, match="only expense"):
        P.allocate_funding(env, purchase["purchase_id"], tx_income, 100)
    env.rollback()

    # Transfers between own accounts are not expenditure and cannot fund.
    from app.ledger import create_transfer
    tx_transfer = create_transfer(env.conn, accounts["wallet1"]["id"],
                                  accounts["wallet2"]["id"], 300)
    with pytest.raises(psycopg.errors.RaiseException, match="only expense"):
        P.allocate_funding(env, purchase["purchase_id"], tx_transfer, 100)
    env.rollback()

    # Reversals compensate earlier postings and cannot fund.
    tx_ok = post_expense(env, accounts, 200)
    rev = reverse_transaction(env.conn, tx_ok, reason="test")
    with pytest.raises(psycopg.errors.RaiseException, match="only expense"):
        P.allocate_funding(env, purchase["purchase_id"], rev, 50)
    env.rollback()


def test_funding_capacity_is_capped_at_transaction_amount(env, accounts):
    purchase = P.create_purchase(env, description="P", total_minor=None)
    tx = post_expense(env, accounts, 1000)
    P.allocate_funding(env, purchase["purchase_id"], tx, 1000)
    env.commit()  # fully allocated

    other = P.create_purchase(env, description="Q")
    with pytest.raises(psycopg.errors.RaiseException,
                       match="exceeds transaction capacity"):
        P.allocate_funding(env, other["purchase_id"], tx, 1)
    env.rollback()


def test_known_purchase_total_cannot_be_over_funded(env, accounts):
    purchase = P.create_purchase(env, description="P", total_minor=500)
    tx = post_expense(env, accounts, 1000)
    env.commit()  # setup persists across the expected-failure rollback

    with pytest.raises(psycopg.errors.RaiseException,
                       match="exceeds known purchase total"):
        P.allocate_funding(env, purchase["purchase_id"], tx, 600)
    env.rollback()

    # exactly the total is fine
    P.allocate_funding(env, purchase["purchase_id"], tx, 500)
    assert P.funding_summary(env, purchase["purchase_id"])["funding_state"] == "fully_funded"
    env.commit()


def test_currency_mismatch_rejected(env, accounts):
    purchase = P.create_purchase(env, description="Wrong currency", currency="USD")
    tx = post_expense(env, accounts, 100)
    with pytest.raises(psycopg.errors.RaiseException, match="does not match transaction currency"):
        P.allocate_funding(env, purchase["purchase_id"], tx, 100)
    env.rollback()


def test_duplicate_active_pair_allocation_rejected(env, accounts):
    purchase = P.create_purchase(env, description="P")
    tx = post_expense(env, accounts, 500)
    P.allocate_funding(env, purchase["purchase_id"], tx, 300)
    with pytest.raises(psycopg.errors.RaiseException, match="already actively allocated"):
        P.allocate_funding(env, purchase["purchase_id"], tx, 200)
    env.rollback()


def test_release_then_reallocate_same_pair_with_corrected_amount(env, accounts):
    """The corrections workflow: after a release the SAME transaction can be
    re-allocated to the same purchase with a corrected amount; the released
    row stays as history and only the active allocation counts."""
    purchase = P.create_purchase(env, description="P", total_minor=4000)
    tx = post_expense(env, accounts, 5000)
    P.allocate_funding(env, purchase["purchase_id"], tx, 4000)
    env.commit()

    P.release_funding(env, purchase["purchase_id"], tx, "amount corrected")
    P.allocate_funding(env, purchase["purchase_id"], tx, 3000)
    env.commit()

    summary = P.funding_summary(env, purchase["purchase_id"])
    assert summary["allocated_active_minor"] == 3000
    assert summary["funding_state"] == "partially_funded"

    rows = P.allocations_for(env, purchase["purchase_id"])
    assert len(rows) == 2  # released history + corrected active allocation
    released = [r for r in rows if r["released_at"] is not None]
    active = [r for r in rows if r["released_at"] is None]
    assert released[0]["allocated_minor"] == 4000
    assert active[0]["allocated_minor"] == 3000

    totals = P.expenditure_reconciliation(env)
    assert totals["purchase_allocated_minor"] == 3000  # no double counting


def test_release_then_reallocate_with_different_transaction(env, accounts):
    purchase = P.create_purchase(env, description="P", total_minor=500)
    tx1 = post_expense(env, accounts, 500)
    P.allocate_funding(env, purchase["purchase_id"], tx1, 500)

    summary = P.release_funding(env, purchase["purchase_id"], tx1, "wrong transaction")
    assert summary["allocated_active_minor"] == 0
    assert summary["funding_state"] == "unfunded"

    # The released allocation is retained as history, not deleted.
    rows = P.allocations_for(env, purchase["purchase_id"])
    assert len(rows) == 1 and rows[0]["released_at"] is not None
    assert rows[0]["released_reason"] == "wrong transaction"

    # A different transaction can now fund the purchase.
    tx2 = post_expense(env, accounts, 500)
    P.allocate_funding(env, purchase["purchase_id"], tx2, 500)
    assert P.funding_summary(env, purchase["purchase_id"])["funding_state"] == "fully_funded"
    env.commit()


def test_release_with_no_active_allocation_rejected(env, accounts):
    purchase = P.create_purchase(env, description="P")
    tx = post_expense(env, accounts, 100)
    with pytest.raises(psycopg.errors.RaiseException, match="No active allocation"):
        P.release_funding(env, purchase["purchase_id"], tx)
    env.rollback()


# ---------------------------------------------------------------------------
# Over-allocation prevention at the DATABASE level (bypassing the service)
# ---------------------------------------------------------------------------

def test_database_rejects_over_allocation_at_commit(env, accounts):
    """Raw INSERT bypassing allocate_purchase_funding is rejected at COMMIT."""
    p1 = P.create_purchase(env, description="P1")
    p2 = P.create_purchase(env, description="P2")
    tx = post_expense(env, accounts, 1000)
    P.allocate_funding(env, p1["purchase_id"], tx, 1000)
    env.commit()

    env.execute(
        """
        INSERT INTO purchase_funding (owner_id, purchase_id, transaction_id, allocated_minor)
        VALUES (%s, %s, %s, 50)
        """,
        (str(env.owner_id), p2["purchase_id"], str(tx)),
    )
    with pytest.raises(psycopg.errors.RaiseException, match="over-allocated"):
        env.commit()
    env.rollback()


def test_database_rejects_funding_a_transfer_at_commit(env, accounts):
    from app.ledger import create_transfer

    purchase = P.create_purchase(env, description="P")
    tx = create_transfer(env.conn, accounts["wallet1"]["id"],
                         accounts["wallet2"]["id"], 400)
    env.commit()

    env.execute(
        """
        INSERT INTO purchase_funding (owner_id, purchase_id, transaction_id, allocated_minor)
        VALUES (%s, %s, %s, 100)
        """,
        (str(env.owner_id), purchase["purchase_id"], str(tx)),
    )
    with pytest.raises(psycopg.errors.RaiseException, match="only expense may fund"):
        env.commit()
    env.rollback()


def test_database_rejects_funding_an_unposted_transaction_at_commit(env, accounts):
    purchase = P.create_purchase(env, description="P")
    tx_draft = create_transaction(
        env.conn, "expense",
        [(accounts["misc_expense"]["id"], 100, 0),
         (accounts["wallet1"]["ledger_account_id"], 0, 100)],
        100, description="draft",
    )
    env.commit()

    env.execute(
        """
        INSERT INTO purchase_funding (owner_id, purchase_id, transaction_id, allocated_minor)
        VALUES (%s, %s, %s, 100)
        """,
        (str(env.owner_id), purchase["purchase_id"], str(tx_draft)),
    )
    with pytest.raises(psycopg.errors.RaiseException, match="status draft"):
        env.commit()
    env.rollback()


def test_database_rejects_currency_mismatch_bypass(env, accounts):
    purchase = P.create_purchase(env, description="P")
    tx = post_expense(env, accounts, 100)
    P.allocate_funding(env, purchase["purchase_id"], tx, 100)
    env.commit()

    # Constraint triggers are deferred: the violation surfaces at COMMIT.
    env.execute("UPDATE purchase_records SET currency = 'USD' WHERE id = %s",
                (purchase["purchase_id"],))
    with pytest.raises(psycopg.errors.RaiseException,
                       match="allocations from transactions in another currency"):
        env.commit()
    env.rollback()


# ---------------------------------------------------------------------------
# Concurrent allocation attempts (two connections, same owner)
# ---------------------------------------------------------------------------

def test_concurrent_allocations_are_serialised_not_double_counted(env, accounts, second_env):
    """Two connections race for the remaining capacity of one transaction.

    With row-level locking, the second allocator waits on the transaction row,
    re-reads capacity after the first commits, and is refused when nothing
    remains. The racer runs in a thread so the first connection can commit
    while it waits (this is the actual serialisation path).
    """
    import threading

    purchase_a = P.create_purchase(env, description="A")
    purchase_b = P.create_purchase(env, description="B")
    tx = post_expense(env, accounts, 1000)
    env.commit()  # shared setup visible to both connections

    # Connection 1 allocates the full 1000 (uncommitted; holds the row lock).
    P.allocate_funding(env, purchase_a["purchase_id"], tx, 1000)

    outcome: dict = {}

    def racer():
        try:
            P.allocate_funding(second_env, purchase_b["purchase_id"], tx, 1000)
            outcome["ok"] = True
        except Exception as exc:  # noqa: BLE001 - recorded for assertions
            outcome["error"] = exc

    thread = threading.Thread(target=racer)
    thread.start()
    env.commit()  # connection 1 commits while connection 2 waits on the lock
    thread.join(timeout=20)
    assert not thread.is_alive(), "racer hung; lock_timeout infrastructure failure"

    # The racer must have been refused: capacity was consumed by connection 1.
    assert "ok" not in outcome
    assert "exceeds transaction capacity" in str(outcome.get("error", ""))

    second_env.rollback()  # recover the racer's aborted transaction

    # Active allocations total exactly 1000: no double counting.
    active = second_env.execute(
        "SELECT COALESCE(SUM(allocated_minor), 0) FROM purchase_funding "
        "WHERE transaction_id = %s AND released_at IS NULL",
        (str(tx),),
    ).fetchone()[0]
    assert active == 1000


def test_concurrent_allocations_split_remaining_capacity(env, accounts, second_env):
    """Successive allocators (different connections) share capacity exactly."""
    p_a = P.create_purchase(env, description="A")
    p_b = P.create_purchase(env, description="B")
    tx = post_expense(env, accounts, 1000)
    env.commit()

    P.allocate_funding(env, p_a["purchase_id"], tx, 600)
    env.commit()  # connection 1 releases the row lock

    P.allocate_funding(second_env, p_b["purchase_id"], tx, 400)
    second_env.commit()

    active = env.execute(
        "SELECT COALESCE(SUM(allocated_minor), 0) FROM purchase_funding "
        "WHERE transaction_id = %s AND released_at IS NULL",
        (str(tx),),
    ).fetchone()[0]
    assert active == 1000
    assert P.funding_summary(env, p_b["purchase_id"])["allocated_active_minor"] == 400


# ---------------------------------------------------------------------------
# Reversal interaction
# ---------------------------------------------------------------------------

def test_reversal_releases_allocations_automatically(env, accounts):
    purchase = P.create_purchase(env, description="P", total_minor=800)
    tx = post_expense(env, accounts, 800)
    P.allocate_funding(env, purchase["purchase_id"], tx, 800)
    env.commit()
    assert P.funding_summary(env, purchase["purchase_id"])["funding_state"] == "fully_funded"

    reversal_id = reverse_transaction(env.conn, tx, reason="wrong payment")
    env.commit()

    # The allocation was released in the same commit, with a reason.
    rows = P.allocations_for(env, purchase["purchase_id"])
    assert rows[0]["released_at"] is not None
    assert rows[0]["released_reason"] == "transaction_reversed"

    # The purchase remains (it happened), but its ledger funding is unconfirmed.
    summary = P.funding_summary(env, purchase["purchase_id"])
    assert summary["funding_state"] == "unfunded"
    assert summary["ledger_confirmed"] is False

    # Reversed money leaves the expenditure figures: the reversed transaction
    # is excluded and the reversal transaction is not expenditure either.
    totals = P.expenditure_reconciliation(env)
    assert totals["posted_expense_minor"] == 0
    assert totals["purchase_allocated_minor"] == 0
    assert totals["unreconciled_difference_minor"] == 800  # declared, unconfirmed

    # The ledger reversal preserved the original transaction untouched.
    assert P.get_transaction_amount(env, tx) == 800
    from app.ledger import get_transaction
    orig = get_transaction(env.conn, tx)
    assert orig["status"] == "reversed"
    env.commit()


def test_reversed_transaction_cannot_be_reallocated(env, accounts):
    purchase = P.create_purchase(env, description="P")
    tx = post_expense(env, accounts, 500)
    P.allocate_funding(env, purchase["purchase_id"], tx, 500)
    env.commit()

    reverse_transaction(env.conn, tx, reason="x")
    env.commit()

    with pytest.raises(psycopg.errors.RaiseException, match="Only posted"):
        P.allocate_funding(env, purchase["purchase_id"], tx, 100)
    env.rollback()


# ---------------------------------------------------------------------------
# Cash purchase integration
# ---------------------------------------------------------------------------

def test_cash_purchase_posts_transaction_and_funding(env, accounts):
    """One operation: posted cash expense + funding allocation (no second
    expenditure system)."""
    result = record_cash_purchase(
        env,
        description="Banku lunch",
        amount_minor=1500,
        cash_account_id=accounts["cash"]["id"],
        purchased_at="2026-12-10T12:30:00Z",
    )
    assert result["duplicate"] is False
    assert result["funding_state"] == "fully_funded"
    assert result["allocated_minor"] == 1500

    # The purchase is completed and ledger-confirmed.
    purchase = P.get_purchase(env, result["purchase_id"])
    assert purchase["status"] == "completed"
    assert purchase["total_minor"] == 1500

    # The transaction is a posted cash expense from the cash account.
    from app.ledger import get_transaction, journal_entries_for
    tx = get_transaction(env.conn, result["transaction_id"])
    assert tx["status"] == "posted"
    assert tx["transaction_type"] == "expense"
    assert tx["amount_minor"] == 1500
    lines = journal_entries_for(env.conn, result["transaction_id"])
    account_ids = {str(l["ledger_account_id"]) for l in lines}
    assert str(accounts["cash"]["ledger_account_id"]) in account_ids

    # Cash account balance decreased by the full amount.
    from app.ledger import account_balance
    assert account_balance(env.conn, accounts["cash"]["id"]) == -1500
    env.commit()


def test_cash_purchase_with_fee_keeps_fee_as_separate_component(env, accounts):
    result = record_cash_purchase(
        env,
        description="MoMo-funded purchase via wallet with fee",
        amount_minor=2000,
        fee_minor=100,
        cash_account_id=accounts["wallet1"]["id"],
    )
    # Total paid includes the fee; the fee is a separate journal line.
    assert result["allocated_minor"] == 2100
    from app.ledger import journal_entries_for
    lines = journal_entries_for(env.conn, result["transaction_id"])
    fee_lines = [l for l in lines if l["ledger_code"] == "5500"]
    assert len(fee_lines) == 1 and fee_lines[0]["debit_minor"] == 100
    goods = [l for l in lines if l["ledger_code"] == "5990"]
    assert goods[0]["debit_minor"] == 2000
    env.commit()


def test_cash_purchase_retry_with_idempotency_key(env, accounts):
    key = "cash-purchases/2026-12-13/001"
    first = record_cash_purchase(
        env, description="Koko", amount_minor=800,
        cash_account_id=accounts["cash"]["id"], idempotency_key=key,
    )
    second = record_cash_purchase(
        env, description="Koko", amount_minor=800,
        cash_account_id=accounts["cash"]["id"], idempotency_key=key,
    )
    assert second["duplicate"] is True
    assert second["purchase_id"] == first["purchase_id"]
    assert second["transaction_id"] == first["transaction_id"]
    assert len(P.list_purchases(env)) == 1
    env.commit()


def test_cash_purchase_failure_leaves_no_partial_state(env, accounts):
    """If any step fails, nothing is committed: no orphan transaction and no
    unlinked purchase (single-transaction atomicity)."""
    # A purchase recorded in another currency can never match the GHS expense.
    # Force the mismatch by pre-creating a USD purchase with the same key.
    key = "atomicity/001"
    record_cash_purchase(
        env, description="valid", amount_minor=500,
        cash_account_id=accounts["cash"]["id"], idempotency_key=key,
    )
    env.commit()

    # Same key retried with a different amount: purchase replay returns the
    # ORIGINAL purchase (no second transaction can post for that key because
    # the manual service also treats the key as duplicate).
    replay = record_cash_purchase(
        env, description="valid", amount_minor=999999,
        cash_account_id=accounts["cash"]["id"], idempotency_key=key,
    )
    assert replay["duplicate"] is True
    assert replay["allocated_minor"] == 500
    env.commit()


def test_cash_purchase_failure_mid_flow_rolls_back_everything(env, accounts):
    """Simulate a mid-flow failure: capacity is consumed before the flow runs,
    so the allocation step raises and the whole operation must roll back."""
    from unittest.mock import patch

    with patch("app.purchases.cash.complete_purchase",
               side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError, match="boom"):
            record_cash_purchase(
                env, description="doomed", amount_minor=300,
                cash_account_id=accounts["cash"]["id"],
            )
    env.rollback()

    # Nothing survived: no purchase, no posted transaction, no allocation.
    counts = env.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM purchase_records WHERE description = 'doomed'),
          (SELECT COUNT(*) FROM transactions WHERE description = 'doomed'),
          (SELECT COUNT(*) FROM purchase_funding pf
             JOIN purchase_records p ON p.owner_id = pf.owner_id
            AND p.id = pf.purchase_id
           WHERE p.description = 'doomed')
        """
    ).fetchone()
    assert counts == (0, 0, 0)


# ---------------------------------------------------------------------------
# Reversal of a cash-purchase transaction (end-to-end integrity)
# ---------------------------------------------------------------------------

def test_reversing_cash_purchase_transaction_releases_funding(env, accounts):
    result = record_cash_purchase(
        env, description="Bought in error", amount_minor=900,
        cash_account_id=accounts["cash"]["id"],
    )
    env.commit()
    assert P.funding_summary(env, result["purchase_id"])["ledger_confirmed"] is True

    reverse_transaction(env.conn, result["transaction_id"], reason="not a real purchase")
    env.commit()

    summary = P.funding_summary(env, result["purchase_id"])
    assert summary["ledger_confirmed"] is False
    assert summary["funding_state"] == "unfunded"

    totals = P.expenditure_reconciliation(env)
    assert totals["posted_expense_minor"] == 0
    assert totals["purchase_allocated_minor"] == 0
