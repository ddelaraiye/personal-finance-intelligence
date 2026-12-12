"""Acceptance tests AT-030..AT-038: acquisition pipeline (Milestone 2).

Runs against a FRESH throwaway database per session (conftest), through the
pfi_app role with RLS owner context, exercising the pipeline end to end:
filter -> dedup -> parse -> review -> post, plus the manual cash service and
database-level duplicate protection.
"""

from __future__ import annotations

import pytest

from app.ingestion import (
    ApprovalError,
    IngestionService,
    record_manual_cash_transaction,
)
from app.ledger import account_balance, ledger_type_totals
from tests import ingestion_fixtures as fx


@pytest.fixture()
def svc(env):
    """Ingestion service for the test owner with wallet identities mapped."""
    service = IngestionService(env)
    return service


@pytest.fixture()
def mapped_wallets(svc, accounts):
    """Bind the synthetic wallet identifiers to the two MTN wallets."""
    svc.bind_external_key(accounts["wallet1"]["id"], fx.WALLET_1)
    svc.bind_external_key(accounts["wallet2"]["id"], fx.WALLET_2)
    return accounts


# ---------------------------------------------------------------------------
# AT-030: same source message imported twice -> one event
# ---------------------------------------------------------------------------

def test_at030_same_message_ingested_twice_creates_one_event(env, svc, mapped_wallets):
    first = svc.ingest_message(fx.payment_message("2601000001"))
    assert first.status == "posted"
    assert first.transaction_id

    second = svc.ingest_message(fx.payment_message("2601000001"))
    assert second.status == "duplicate"
    assert second.source_message_id == first.source_message_id
    assert second.detail.get("existing_transaction_id") == first.transaction_id

    # One message, one parser run, one transaction.
    messages = env.execute(
        "SELECT count(*) FROM source_messages WHERE source_fingerprint = %s",
        (fx.payment_message("2601000001").fingerprint(),),
    ).fetchone()[0]
    runs = env.execute("SELECT count(*) FROM parser_runs").fetchone()[0]
    txs = env.execute("SELECT count(*) FROM transactions WHERE status = 'posted'").fetchone()[0]
    assert (messages, runs, txs) == (1, 1, 1)

    # Balance reflects a single posting of 2,550 minor units.
    w1 = mapped_wallets["wallet1"]["id"]
    assert account_balance(env.conn, w1) == -2550


def test_at030b_same_provider_reference_via_reworded_message_never_posts_twice(
    env, svc, mapped_wallets
):
    """Layer-2 dedup: different fingerprint, same provider reference."""
    first = svc.ingest_message(fx.payment_message("2601000001"))
    assert first.status == "posted"
    second = svc.ingest_message(fx.reworded_same_reference("2601000001"))
    assert second.status == "duplicate_event"
    assert second.transaction_id == first.transaction_id
    txs = env.execute("SELECT count(*) FROM transactions WHERE status = 'posted'").fetchone()[0]
    assert txs == 1
    # Database backstop: the unique provider-reference index exists.
    index = env.execute(
        "SELECT 1 FROM pg_indexes WHERE indexname = 'uq_transactions_owner_external_ref'"
    ).fetchone()
    assert index


# ---------------------------------------------------------------------------
# AT-031: same amount + similar timestamps on different accounts stay separate
# ---------------------------------------------------------------------------

def test_at031_same_amount_similar_timestamps_not_merged(env, svc, mapped_wallets):
    a, b = fx.same_amount_pair()
    out_a = svc.ingest_message(a)
    out_b = svc.ingest_message(b)
    assert out_a.status == "posted"
    assert out_b.status == "posted"
    assert out_a.transaction_id != out_b.transaction_id

    w1_balance = account_balance(env.conn, mapped_wallets["wallet1"]["id"])
    w2_balance = account_balance(env.conn, mapped_wallets["wallet2"]["id"])
    assert w1_balance == -2000
    assert w2_balance == -2000

    rows = env.execute(
        """
        SELECT external_reference FROM transactions
        WHERE status = 'posted' ORDER BY external_reference
        """
    ).fetchall()
    assert [r[0] for r in rows] == ["2602000001", "2602000002"]


# ---------------------------------------------------------------------------
# AT-032: unknown message becomes review item, creates no ledger posting
# ---------------------------------------------------------------------------

def test_at032_unknown_message_becomes_review_item(env, svc, mapped_wallets):
    outcome = svc.ingest_message(fx.unknown_financial_message())
    assert outcome.status == "needs_review"
    assert outcome.detail["event_type"] == "unknown"

    txs = env.execute("SELECT count(*) FROM transactions").fetchone()[0]
    assert txs == 0

    queue = svc.review_queue()
    assert len(queue) == 1
    assert str(queue[0]["parser_run_id"]) == outcome.parser_run_id

    # Unknown messages cannot be approved into a posting.
    with pytest.raises(ApprovalError):
        svc.approve(outcome.parser_run_id)

    # Rejection closes the item with no ledger effect.
    rejected = svc.reject(outcome.parser_run_id, note="not a transaction message")
    assert rejected.status == "rejected"
    assert svc.review_queue() == []
    assert env.execute("SELECT count(*) FROM transactions").fetchone()[0] == 0
    status = env.execute(
        "SELECT processing_status FROM source_messages WHERE id = %s",
        (outcome.source_message_id,),
    ).fetchone()[0]
    assert status == "ignored"


# ---------------------------------------------------------------------------
# AT-033: balance notification is not income
# ---------------------------------------------------------------------------

def test_at033_balance_notification_is_not_income(env, svc, mapped_wallets):
    outcome = svc.ingest_message(fx.balance_notification())
    assert outcome.status == "non_financial_event"

    txs = env.execute("SELECT count(*) FROM transactions").fetchone()[0]
    assert txs == 0
    totals = ledger_type_totals(env.conn, "income")
    assert totals == {"debits": 0, "credits": 0}
    assert svc.review_queue() == []

    msg_status = env.execute(
        "SELECT processing_status FROM source_messages WHERE id = %s",
        (outcome.source_message_id,),
    ).fetchone()[0]
    assert msg_status == "ignored"


# ---------------------------------------------------------------------------
# AT-034: fee component posted separately from principal
# ---------------------------------------------------------------------------

def test_at034_fee_posted_separately_from_principal(env, svc, mapped_wallets):
    outcome = svc.ingest_message(fx.cash_out_message("2601000004"))
    assert outcome.status == "posted"

    lines = env.execute(
        """
        SELECT la.code, la.account_type, je.debit_minor, je.credit_minor
        FROM journal_entries je
        JOIN ledger_accounts la ON la.owner_id = je.owner_id AND la.id = je.ledger_account_id
        JOIN transactions t ON t.owner_id = je.owner_id AND t.id = je.transaction_id
        WHERE t.external_reference = '2601000004'
        ORDER BY je.debit_minor DESC, la.code
        """
    ).fetchall()
    # cash asset debit 10000, fee expense debit 100, wallet asset credit 10100
    assert lines == [
        ("1030", "asset", 10000, 0),  # cash ledger asset (allocated third)
        ("5500", "expense", 100, 0),  # withdrawal fees
        ("1010", "asset", 0, 10100),  # wallet 1 asset
    ]

    fee_totals = ledger_type_totals(env.conn, "expense")
    assert fee_totals["debits"] == 100  # only the fee is expenditure

    assert account_balance(env.conn, mapped_wallets["cash"]["id"]) == 10000
    assert account_balance(env.conn, mapped_wallets["wallet1"]["id"]) == -10100


# ---------------------------------------------------------------------------
# AT-035: parser output stores parser version and confidence
# ---------------------------------------------------------------------------

def test_at035_parser_version_and_confidence_stored(env, svc, mapped_wallets):
    outcome = svc.ingest_message(fx.payment_message("2601000001"))
    assert outcome.status == "posted"
    row = env.execute(
        """
        SELECT parser_name, parser_version, confidence, result
        FROM parser_runs WHERE id = %s
        """,
        (outcome.parser_run_id,),
    ).fetchone()
    assert row[0] == "mtn_sms"
    assert row[1] == "mtn_sms_v0"
    assert float(row[2]) == 0.97
    result = row[3]
    for key in (
        "provider", "candidate_account_key", "event_type", "amount_minor",
        "fee_minor", "currency", "occurred_at", "provider_reference",
        "status", "confidence", "requires_review", "parser_version",
    ):
        assert key in result
    assert result["provider_reference"] == "2601000001"
    assert result["amount_minor"] == 2550


# ---------------------------------------------------------------------------
# AT-036: unresolved wallet identity enters review queue
# ---------------------------------------------------------------------------

def test_at036_unresolved_wallet_enters_review_then_approve_binds_account(
    env, svc, mapped_wallets
):
    outcome = svc.ingest_message(fx.unresolved_wallet_payment("2601000044"))
    assert outcome.status == "needs_review"
    assert outcome.detail["reason"] == "wallet identity unresolved"
    assert str(svc.review_queue()[0]["parser_run_id"]) == outcome.parser_run_id
    assert env.execute("SELECT count(*) FROM transactions").fetchone()[0] == 0

    posted = svc.approve(
        outcome.parser_run_id,
        account_id=mapped_wallets["wallet1"]["id"],
        note="user confirmed this wallet id belongs to wallet 1",
    )
    assert posted.status == "posted"

    run = env.execute(
        "SELECT review_status, resulting_transaction_id FROM parser_runs WHERE id = %s",
        (outcome.parser_run_id,),
    ).fetchone()
    assert run[0] == "approved"
    assert str(run[1]) == posted.transaction_id
    assert svc.review_queue() == []
    assert account_balance(env.conn, mapped_wallets["wallet1"]["id"]) == -2550


def test_at036b_approve_without_resolving_account_is_rejected(env, svc, mapped_wallets):
    outcome = svc.ingest_message(fx.unresolved_wallet_payment("2601000045"))
    assert outcome.status == "needs_review"
    with pytest.raises(ApprovalError):
        svc.approve(outcome.parser_run_id)


# ---------------------------------------------------------------------------
# AT-037: reversal links to original where resolvable; otherwise review
# ---------------------------------------------------------------------------

def test_at037a_resolvable_reversal_links_and_restores_balance(env, svc, mapped_wallets):
    payment = svc.ingest_message(fx.payment_message("2601000001"))
    assert payment.status == "posted"
    assert account_balance(env.conn, mapped_wallets["wallet1"]["id"]) == -2550

    reversal = svc.ingest_message(fx.reversal_message(original_ref="2601000001"))
    assert reversal.status == "posted"

    original = env.execute(
        """
        SELECT t.status, r.id, r.transaction_type
        FROM transactions t
        JOIN transactions r ON r.owner_id = t.owner_id AND r.id = t.reversed_by_transaction_id
        WHERE t.owner_id = %s AND t.external_reference = '2601000001'
        """,
        (str(env.owner_id),),
    ).fetchone()
    assert original[0] == "reversed"
    assert original[2] == "reversal"

    # Balance restored to zero; the original row is preserved.
    assert account_balance(env.conn, mapped_wallets["wallet1"]["id"]) == 0
    preserved = env.execute(
        "SELECT count(*) FROM transactions WHERE external_reference = '2601000001'"
    ).fetchone()[0]
    assert preserved == 1

    reversal_meta = env.execute(
        "SELECT reverses_transaction_id FROM transactions WHERE id = %s",
        (reversal.transaction_id,),
    ).fetchone()
    assert reversal_meta[0] is not None


def test_at037b_unresolvable_reversal_enters_review(env, svc, mapped_wallets):
    outcome = svc.ingest_message(
        fx.reversal_message(original_ref="2699999999", ref="2601000098")
    )
    assert outcome.status == "needs_review"
    assert outcome.detail["reason"] == "reversal target not resolvable"
    assert str(svc.review_queue()[0]["parser_run_id"]) == outcome.parser_run_id
    assert env.execute("SELECT count(*) FROM transactions").fetchone()[0] == 0

    # Approval with an explicit original transaction id completes the flow.
    seed = svc.ingest_message(fx.credit_message("2601000002"))
    assert seed.status == "posted"
    seed_tx = env.execute(
        "SELECT id FROM transactions WHERE external_reference = '2601000002'"
    ).fetchone()[0]
    posted = svc.approve(outcome.parser_run_id, original_transaction_id=str(seed_tx))
    assert posted.status == "posted"
    assert posted.detail["reverses"] == str(seed_tx)


# ---------------------------------------------------------------------------
# AT-038: OTP-like and unrelated messages are excluded from ingestion
# ---------------------------------------------------------------------------

def test_at038_otp_and_unrelated_messages_excluded_before_persistence(env, svc, mapped_wallets):
    before = env.execute("SELECT count(*) FROM source_messages").fetchone()[0]
    otp = svc.ingest_message(fx.otp_message())
    unrelated = svc.ingest_message(fx.unrelated_message())
    assert otp.status == "excluded"
    assert otp.detail["classification"] == "otp"
    assert unrelated.status == "excluded"
    assert unrelated.detail["classification"] == "unrelated"

    after = env.execute("SELECT count(*) FROM source_messages").fetchone()[0]
    assert after == before  # nothing was persisted
    assert env.execute("SELECT count(*) FROM parser_runs").fetchone()[0] == 0
    assert env.execute("SELECT count(*) FROM transactions").fetchone()[0] == 0
    assert svc.review_queue() == []


# ---------------------------------------------------------------------------
# Pipeline completeness: remaining event types
# ---------------------------------------------------------------------------

def test_pipeline_money_received_credits_income(env, svc, mapped_wallets):
    outcome = svc.ingest_message(fx.credit_message("2601000002"))
    assert outcome.status == "posted"
    assert account_balance(env.conn, mapped_wallets["wallet2"]["id"]) == 50000
    totals = ledger_type_totals(env.conn, "income")
    assert totals["credits"] == 50000


def test_pipeline_wallet_transfer_moves_between_own_wallets(env, svc, mapped_wallets):
    outcome = svc.ingest_message(fx.transfer_message("2601000003"))
    assert outcome.status == "posted"
    assert account_balance(env.conn, mapped_wallets["wallet1"]["id"]) == -10000
    assert account_balance(env.conn, mapped_wallets["wallet2"]["id"]) == 10000
    # Transfers are not income or expense (AT-012 rule holds through ingestion).
    income = ledger_type_totals(env.conn, "income")
    expense = ledger_type_totals(env.conn, "expense")
    assert income == {"debits": 0, "credits": 0}
    assert expense == {"debits": 0, "credits": 0}


def test_pipeline_cash_deposit(env, svc, mapped_wallets):
    outcome = svc.ingest_message(fx.cash_in_message("2601000005"))
    assert outcome.status == "posted"
    assert account_balance(env.conn, mapped_wallets["wallet1"]["id"]) == 5000
    assert account_balance(env.conn, mapped_wallets["cash"]["id"]) == -5000


def test_pipeline_failed_transaction_creates_no_posting(env, svc, mapped_wallets):
    outcome = svc.ingest_message(fx.failed_message("2601000077"))
    assert outcome.status == "non_financial_event"
    assert env.execute("SELECT count(*) FROM transactions").fetchone()[0] == 0


# ---------------------------------------------------------------------------
# Manual cash service (Milestone 2 deliverable) with idempotency
# ---------------------------------------------------------------------------

def test_manual_cash_expense_and_idempotent_retry(env, mapped_wallets):
    cash = mapped_wallets["cash"]["id"]
    first = record_manual_cash_transaction(
        env,
        event_type="expense",
        amount_minor=1250,
        account_id=cash,
        description="Manual taxi fare",
        idempotency_key="manual-2026-12-01-001",
    )
    assert first["duplicate"] is False
    assert account_balance(env.conn, cash) == -1250

    retry = record_manual_cash_transaction(
        env,
        event_type="expense",
        amount_minor=1250,
        account_id=cash,
        description="Manual taxi fare",
        idempotency_key="manual-2026-12-01-001",
    )
    assert retry["duplicate"] is True
    assert retry["transaction_id"] == first["transaction_id"]
    assert account_balance(env.conn, cash) == -1250  # not debited twice


def test_manual_cash_withdrawal_with_fee(env, mapped_wallets):
    result = record_manual_cash_transaction(
        env,
        event_type="cash_withdrawal",
        amount_minor=10000,
        wallet_id=mapped_wallets["wallet1"]["id"],
        cash_account_id=mapped_wallets["cash"]["id"],
        fee_minor=100,
    )
    assert result["duplicate"] is False
    assert account_balance(env.conn, mapped_wallets["wallet1"]["id"]) == -10100
    assert account_balance(env.conn, mapped_wallets["cash"]["id"]) == 10000
    totals = ledger_type_totals(env.conn, "expense")
    assert totals["debits"] == 100  # fee is expenditure; principal is not
