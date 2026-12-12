"""AT-010 .. AT-020: Ledger behaviour, integrity and immutability.

Transaction discipline: each test receives a fresh owner and an uncommitted
application transaction. Data that must be visible to other connections (or
that must survive a deliberate failed commit) is committed explicitly;
expected-failure attempts are followed by rollback so the connection stays
usable.
"""

from __future__ import annotations

import uuid

import psycopg
import pytest

from app.ledger import (
    account_balance,
    create_transfer,
    create_transaction,
    get_transaction,
    journal_entries_for,
    ledger_type_totals,
    post_transaction,
    reverse_transaction,
)


def _post_expense(env, accounts, amount_minor, *, category_id=None, description="test expense",
                  expense_ledger=None):
    expense_ledger = expense_ledger or accounts["misc_expense"]
    tx_id = create_transaction(
        env.conn,
        "expense",
        [
            (expense_ledger["id"], amount_minor, 0),
            (accounts["wallet1"]["ledger_account_id"], 0, amount_minor),
        ],
        amount_minor,
        description=description,
        category_id=category_id,
    )
    post_transaction(env.conn, tx_id)
    return tx_id


def _post_income(env, accounts, amount_minor, description="test income"):
    tx_id = create_transaction(
        env.conn,
        "income",
        [
            (accounts["wallet1"]["ledger_account_id"], amount_minor, 0),
            (accounts["income"]["id"], 0, amount_minor),
        ],
        amount_minor,
        description=description,
    )
    post_transaction(env.conn, tx_id)
    return tx_id


def _expense_net(env) -> int:
    totals = ledger_type_totals(env.conn, "expense")
    return totals["debits"] - totals["credits"]


# ---------------------------------------------------------------------------
# AT-010: GHS 25.50 expense debits expense, credits wallet, 2550 minor units
# ---------------------------------------------------------------------------

def test_at010_expense_2550_minor_units(env, accounts):
    tx_id = create_transaction(
        env.conn,
        "expense",
        [
            (accounts["food"]["id"], 2550, 0),
            (accounts["wallet1"]["ledger_account_id"], 0, 2550),
        ],
        2550,
        description="Lunch GHS 25.50 from MTN wallet 1",
    )
    assert get_transaction(env.conn, tx_id)["status"] == "draft"
    post_transaction(env.conn, tx_id)
    env.commit()

    tx = get_transaction(env.conn, tx_id)
    assert tx["status"] == "posted"
    assert tx["amount_minor"] == 2550

    lines = journal_entries_for(env.conn, tx_id)
    assert len(lines) == 2
    by_code = {l["ledger_code"]: l for l in lines}
    assert by_code[accounts["food"]["code"]]["debit_minor"] == 2550
    assert by_code[accounts["food"]["code"]]["credit_minor"] == 0
    assert by_code[accounts["wallet1"]["ledger_code"]]["credit_minor"] == 2550
    assert by_code[accounts["wallet1"]["ledger_code"]]["debit_minor"] == 0

    assert account_balance(env.conn, accounts["wallet1"]["id"]) == -2550
    assert _expense_net(env) == 2550


def test_at010b_transaction_with_category(env, accounts):
    food_category = env.conn.execute(
        "SELECT id FROM transaction_categories WHERE name = 'Food'"
    ).fetchone()[0]
    tx_id = _post_expense(env, accounts, 1200, category_id=food_category)
    assert get_transaction(env.conn, tx_id)["category_id"] == food_category


# ---------------------------------------------------------------------------
# AT-011: receive GHS 500, wallet increases, income account credited
# ---------------------------------------------------------------------------

def test_at011_receive_500_credits_income(env, accounts):
    tx_id = create_transaction(
        env.conn,
        "income",
        [
            (accounts["wallet1"]["ledger_account_id"], 50000, 0),
            (accounts["allowance"]["id"], 0, 50000),
        ],
        50000,
        description="Allowance GHS 500",
    )
    post_transaction(env.conn, tx_id)
    env.commit()

    assert account_balance(env.conn, accounts["wallet1"]["id"]) == 50000
    income = ledger_type_totals(env.conn, "income")
    assert income["credits"] == 50000

    lines = journal_entries_for(env.conn, tx_id)
    credit_line = next(l for l in lines if l["ledger_code"] == accounts["allowance"]["code"])
    assert credit_line["credit_minor"] == 50000
    assert credit_line["debit_minor"] == 0


# ---------------------------------------------------------------------------
# AT-012: transfer between own wallets moves money, not income/expense
# ---------------------------------------------------------------------------

def test_at012_internal_transfer_is_not_income_or_expense(env, accounts):
    _post_expense(env, accounts, 2550, description="baseline expense")
    _post_income(env, accounts, 20000, description="baseline income")
    env.commit()
    expense_before = ledger_type_totals(env.conn, "expense")
    income_before = ledger_type_totals(env.conn, "income")

    w1_before = account_balance(env.conn, accounts["wallet1"]["id"])
    w2_before = account_balance(env.conn, accounts["wallet2"]["id"])

    tx_id = create_transfer(env.conn, accounts["wallet1"]["id"], accounts["wallet2"]["id"], 10000)
    env.commit()

    tx = get_transaction(env.conn, tx_id)
    assert tx["transaction_type"] == "transfer"
    assert tx["status"] == "posted"
    assert tx["transfer_group_id"] is not None

    assert account_balance(env.conn, accounts["wallet1"]["id"]) == w1_before - 10000
    assert account_balance(env.conn, accounts["wallet2"]["id"]) == w2_before + 10000

    assert ledger_type_totals(env.conn, "expense") == expense_before
    assert ledger_type_totals(env.conn, "income") == income_before


def test_at012b_transfer_rejects_bad_inputs(env, accounts):
    with pytest.raises(psycopg.errors.RaiseException, match="different accounts"):
        create_transfer(env.conn, accounts["wallet1"]["id"], accounts["wallet1"]["id"], 1000)
    env.rollback()

    with pytest.raises(psycopg.errors.RaiseException, match="positive"):
        create_transfer(env.conn, accounts["wallet1"]["id"], accounts["wallet2"]["id"], 0)
    env.rollback()


# ---------------------------------------------------------------------------
# AT-013: withdrawal GHS 100 + GHS 1 fee
# ---------------------------------------------------------------------------

def test_at013_withdrawal_with_separate_fee(env, accounts):
    cash_before = account_balance(env.conn, accounts["cash"]["id"])
    w1_before = account_balance(env.conn, accounts["wallet1"]["id"])
    expense_before = _expense_net(env)

    tx_id = create_transaction(
        env.conn,
        "cash_withdrawal",
        [
            (accounts["cash"]["ledger_account_id"], 10000, 0),
            (accounts["withdrawal_fees"]["id"], 100, 0),
            (accounts["wallet1"]["ledger_account_id"], 0, 10100),
        ],
        10100,
        description="Withdraw GHS 100 cash, GHS 1 fee",
    )
    post_transaction(env.conn, tx_id)
    env.commit()

    assert account_balance(env.conn, accounts["cash"]["id"]) == cash_before + 10000
    assert account_balance(env.conn, accounts["wallet1"]["id"]) == w1_before - 10100
    assert _expense_net(env) == expense_before + 100

    lines = journal_entries_for(env.conn, tx_id)
    assert len(lines) == 3
    fee_line = next(l for l in lines if l["ledger_code"] == accounts["withdrawal_fees"]["code"])
    assert fee_line["debit_minor"] == 100 and fee_line["credit_minor"] == 0


# ---------------------------------------------------------------------------
# AT-014: unbalanced posting rejected — by function AND by database
# ---------------------------------------------------------------------------

def _unbalanced_draft(env, accounts, description) -> uuid.UUID:
    tx_id = create_transaction(
        env.conn,
        "expense",
        [
            (accounts["food"]["id"], 5000, 0),
            (accounts["wallet1"]["ledger_account_id"], 0, 4000),
        ],
        5000,
        description=description,
    )
    env.commit()  # persist the draft; the posting attempt starts clean
    return tx_id


def test_at014a_post_function_rejects_unbalanced_transaction(env, accounts):
    tx_id = _unbalanced_draft(env, accounts, "unbalanced via function")
    with pytest.raises(psycopg.errors.RaiseException, match="not balanced"):
        post_transaction(env.conn, tx_id)
    env.rollback()
    assert get_transaction(env.conn, tx_id)["status"] == "draft"


def test_at014b_database_rejects_unbalanced_posted_transaction_at_commit(env, accounts):
    """Bypass the controlled function entirely: set status='posted' directly.

    The deferred constraint trigger must reject this at COMMIT time.
    """
    tx_id = _unbalanced_draft(env, accounts, "unbalanced direct status flip")
    env.conn.execute("UPDATE transactions SET status = 'posted' WHERE id = %s", (tx_id,))

    with pytest.raises(psycopg.errors.RaiseException, match="not balanced"):
        env.commit()

    env.rollback()
    assert get_transaction(env.conn, tx_id)["status"] == "draft"


def test_at014c_database_rejects_posted_transaction_without_two_lines(env, accounts):
    tx_id = uuid.uuid4()
    env.conn.execute(
        """
        INSERT INTO transactions (owner_id, id, transaction_type, amount_minor, description)
        VALUES (%s, %s, 'expense', 1000, 'no journal lines')
        """,
        (str(env.owner_id), tx_id),
    )
    env.commit()
    env.conn.execute("UPDATE transactions SET status = 'posted' WHERE id = %s", (tx_id,))
    with pytest.raises(psycopg.errors.RaiseException, match="fewer than two journal entries"):
        env.commit()
    env.rollback()
    assert get_transaction(env.conn, tx_id)["status"] == "draft"


# ---------------------------------------------------------------------------
# AT-015 / AT-016: journal row must have exactly one of debit or credit
# ---------------------------------------------------------------------------

def _draft_pair(env, accounts) -> uuid.UUID:
    tx_id = create_transaction(
        env.conn, "expense",
        [(accounts["food"]["id"], 100, 0), (accounts["wallet1"]["ledger_account_id"], 0, 100)],
        100,
    )
    return tx_id


def test_at015_both_debit_and_credit_rejected(env, accounts):
    tx_id = _draft_pair(env, accounts)
    with pytest.raises(psycopg.errors.CheckViolation):
        env.conn.execute(
            """
            INSERT INTO journal_entries
                (owner_id, transaction_id, ledger_account_id, debit_minor, credit_minor)
            VALUES (%s, %s, %s, 100, 100)
            """,
            (str(env.owner_id), tx_id, accounts["food"]["id"]),
        )
    env.rollback()


def test_at016_neither_debit_nor_credit_rejected(env, accounts):
    tx_id = _draft_pair(env, accounts)
    with pytest.raises(psycopg.errors.CheckViolation):
        env.conn.execute(
            """
            INSERT INTO journal_entries
                (owner_id, transaction_id, ledger_account_id, debit_minor, credit_minor)
            VALUES (%s, %s, %s, 0, 0)
            """,
            (str(env.owner_id), tx_id, accounts["food"]["id"]),
        )
    env.rollback()


# ---------------------------------------------------------------------------
# AT-017: posted journal entries and transactions are immutable
# ---------------------------------------------------------------------------

def _posted_expense_committed(env, accounts) -> uuid.UUID:
    tx_id = create_transaction(
        env.conn, "expense",
        [(accounts["food"]["id"], 2550, 0), (accounts["wallet1"]["ledger_account_id"], 0, 2550)],
        2550,
    )
    post_transaction(env.conn, tx_id)
    env.commit()
    return tx_id


def test_at017_posted_journal_entries_cannot_be_edited_or_deleted(env, accounts):
    tx_id = _posted_expense_committed(env, accounts)
    je_id = journal_entries_for(env.conn, tx_id)[0]["id"]

    with pytest.raises(psycopg.errors.RaiseException, match="immutable; use a reversal"):
        env.conn.execute("UPDATE journal_entries SET debit_minor = 9999 WHERE id = %s", (je_id,))
    env.rollback()

    with pytest.raises(psycopg.errors.RaiseException, match="immutable; use a reversal"):
        env.conn.execute("DELETE FROM journal_entries WHERE id = %s", (je_id,))
    env.rollback()

    with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
        env.conn.execute(
            "UPDATE transactions SET description = 'rewritten history' WHERE id = %s", (tx_id,)
        )
    env.rollback()

    with pytest.raises(psycopg.errors.RaiseException, match="cannot be deleted"):
        env.conn.execute("DELETE FROM transactions WHERE id = %s", (tx_id,))
    env.rollback()

    # Original data intact.
    assert get_transaction(env.conn, tx_id)["status"] == "posted"
    assert len(journal_entries_for(env.conn, tx_id)) == 2


# ---------------------------------------------------------------------------
# AT-018: reversal compensates and preserves the original
# ---------------------------------------------------------------------------

def test_at018_reversal_preserves_original_and_restores_balance(env, accounts):
    tx_id = _posted_expense_committed(env, accounts)
    original_lines = journal_entries_for(env.conn, tx_id)
    balance_after_post = account_balance(env.conn, accounts["wallet1"]["id"])
    expense_net_after_post = _expense_net(env)

    reversal_id = reverse_transaction(env.conn, tx_id, reason="duplicate import")
    env.commit()

    original = get_transaction(env.conn, tx_id)
    assert original["status"] == "reversed"
    assert original["reversed_by_transaction_id"] == reversal_id
    # Original journal entries preserved untouched.
    assert journal_entries_for(env.conn, tx_id) == original_lines

    reversal = get_transaction(env.conn, reversal_id)
    assert reversal["transaction_type"] == "reversal"
    assert reversal["status"] == "posted"
    assert reversal["reverses_transaction_id"] == tx_id
    assert reversal["amount_minor"] == 2550
    assert reversal["metadata"].get("reason") == "duplicate import"

    reversal_lines = journal_entries_for(env.conn, reversal_id)
    assert len(reversal_lines) == 2
    debits = {l["ledger_code"]: l["debit_minor"] for l in reversal_lines}
    credits = {l["ledger_code"]: l["credit_minor"] for l in reversal_lines}
    assert debits[accounts["wallet1"]["ledger_code"]] == 2550
    assert credits[accounts["food"]["code"]] == 2550

    # Net effect on wallet and expense totals is zero.
    assert account_balance(env.conn, accounts["wallet1"]["id"]) == balance_after_post + 2550
    assert _expense_net(env) == expense_net_after_post - 2550

    # Reversing twice is rejected (status guard fires first; the
    # already-reversed guard covers the same invariant).
    with pytest.raises(
        psycopg.errors.RaiseException, match="can be reversed|already been reversed"
    ):
        reverse_transaction(env.conn, tx_id, reason="again")
    env.rollback()


# ---------------------------------------------------------------------------
# AT-019: pending / draft / needs_review transactions do not affect balances
# ---------------------------------------------------------------------------

def test_at019_unposted_transactions_do_not_affect_balances(env, accounts):
    """Regression test for the supplied balance-view defect: journal lines
    whose transaction is not posted/reversed (LEFT JOIN miss, t.id IS NULL)
    must contribute nothing to confirmed balances."""
    w1_before = account_balance(env.conn, accounts["wallet1"]["id"])
    assert w1_before == 0

    for status in ("draft", "pending", "needs_review"):
        create_transaction(
            env.conn, "expense",
            [
                (accounts["food"]["id"], 7000, 0),
                (accounts["wallet1"]["ledger_account_id"], 0, 7000),
            ],
            7000,
            status=status,
            description=f"unposted {status}",
        )
    env.commit()

    assert account_balance(env.conn, accounts["wallet1"]["id"]) == w1_before
    assert _expense_net(env) == 0

    # Posting one of them brings exactly that transaction into the balance.
    draft_tx = env.conn.execute(
        "SELECT id FROM transactions WHERE status = 'draft'"
    ).fetchone()[0]
    post_transaction(env.conn, draft_tx)
    env.commit()
    assert account_balance(env.conn, accounts["wallet1"]["id"]) == -7000
    assert _expense_net(env) == 7000


def test_at019b_void_transactions_do_not_affect_balances(env, accounts):
    create_transaction(
        env.conn, "expense",
        [
            (accounts["food"]["id"], 5000, 0),
            (accounts["wallet1"]["ledger_account_id"], 0, 5000),
        ],
        5000,
        status="void",
        description="void transaction",
    )
    env.commit()
    assert account_balance(env.conn, accounts["wallet1"]["id"]) == 0


# ---------------------------------------------------------------------------
# AT-020: integer minor units, no float drift
# ---------------------------------------------------------------------------

def test_at020_money_columns_are_bigint_and_sums_are_exact(env, accounts):
    columns = env.conn.execute(
        """
        SELECT table_name, column_name, data_type
        FROM information_schema.columns
        WHERE table_name IN ('transactions', 'journal_entries')
          AND column_name IN ('amount_minor', 'debit_minor', 'credit_minor')
        ORDER BY table_name, column_name
        """
    ).fetchall()
    assert len(columns) == 3  # transactions.amount_minor, journal_entries.debit/credit_minor
    assert all(row[2] == "bigint" for row in columns), columns

    # Odd amounts that would drift under floating point.
    for i in range(3):
        _post_expense(env, accounts, 3333, description=f"odd expense {i}")
    env.commit()

    balance = account_balance(env.conn, accounts["wallet1"]["id"])
    assert isinstance(balance, int)
    assert balance == -9999  # exact integer, not -9999.000000001

    totals = ledger_type_totals(env.conn, "expense")
    assert totals["debits"] == 9999
    assert isinstance(totals["debits"], int)

    # Largest supported magnitude round-trips exactly.
    tx_id = create_transaction(
        env.conn, "income",
        [
            (accounts["wallet1"]["ledger_account_id"], 900_719_925_474_099, 0),
            (accounts["income"]["id"], 0, 900_719_925_474_099),
        ],
        900_719_925_474_099,
        description="bigint magnitude check",
    )
    post_transaction(env.conn, tx_id)
    env.commit()
    assert account_balance(env.conn, accounts["wallet1"]["id"]) == -9999 + 900_719_925_474_099
