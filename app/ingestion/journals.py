"""Event-type to journal mapping (pipeline steps 7-8).

Turns a validated ParserOutput plus the resolved financial accounts into a
journal plan: transaction type, header amount (total debits, per DECISIONS
D4) and balanced journal lines. Fee components are separate journal lines so
principal and fee are posted distinctly (ACCOUNTING_RULES section 3D, AT-034).

Defaults use the system chart seeded by seed_default_chart_of_accounts:
  4000 income, 5990 misc expense, 5500 withdrawal fees.
Category classification of ingested transactions is a later-milestone concern
(reporting exposes the unclassified count), so ingested postings intentionally
carry no accounting category yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.ledger import LedgerEnv, ledger_account_by_code


@dataclass
class JournalPlan:
    """A balanced posting plan ready for app.ledger.create_transaction."""

    transaction_type: str
    amount_minor: int  # header amount == total journal debits (D4)
    lines: list[tuple[str, int, int]] = field(default_factory=list)


class JournalMappingError(ValueError):
    """The parsed event cannot be mapped with the resolved accounts."""


def build_journal_plan(
    env: LedgerEnv,
    output,  # app.ingestion.models.ParserOutput
    wallet: dict,  # resolved wallet financial account (+ ledger_account_id)
    cash_account: dict | None,
) -> JournalPlan:
    """Build the journal plan for a postable, non-transfer, non-reversal event."""
    if output.amount_minor is None or output.amount_minor <= 0:
        raise JournalMappingError("event amount must be positive before posting")
    if output.currency != wallet["currency"]:
        raise JournalMappingError(
            f"event currency {output.currency!r} does not match account currency {wallet['currency']!r}"
        )

    wallet_ledger = wallet["ledger_account_id"]
    fee = output.fee_minor or 0
    lines: list[tuple[str, int, int]] = []

    if output.event_type == "money_received":
        income = ledger_account_by_code(env.conn, "4000")
        lines.append((wallet_ledger, output.amount_minor, 0))
        lines.append((income["id"], 0, output.amount_minor))
        return JournalPlan("income", output.amount_minor, lines)

    if output.event_type in ("money_sent", "merchant_payment"):
        expense = ledger_account_by_code(env.conn, "5990")
        lines.append((expense["id"], output.amount_minor, 0))
        total = output.amount_minor
        if fee:
            fees = ledger_account_by_code(env.conn, "5500")
            lines.append((fees["id"], fee, 0))
            total += fee
        lines.append((wallet_ledger, 0, total))
        return JournalPlan("expense", total, lines)

    if output.event_type == "cash_withdrawal":
        if cash_account is None:
            raise JournalMappingError("cash_withdrawal requires an active cash account")
        fees = ledger_account_by_code(env.conn, "5500")
        lines.append((cash_account["ledger_account_id"], output.amount_minor, 0))
        if fee:
            lines.append((fees["id"], fee, 0))
        total = output.amount_minor + fee
        lines.append((wallet_ledger, 0, total))
        return JournalPlan("cash_withdrawal", total, lines)

    if output.event_type == "cash_deposit":
        if cash_account is None:
            raise JournalMappingError("cash_deposit requires an active cash account")
        lines.append((wallet_ledger, output.amount_minor, 0))
        lines.append((cash_account["ledger_account_id"], 0, output.amount_minor))
        return JournalPlan("cash_deposit", output.amount_minor, lines)

    if output.event_type == "transaction_fee":
        if fee <= 0:
            raise JournalMappingError("standalone transaction_fee requires fee_minor > 0")
        fees = ledger_account_by_code(env.conn, "5500")
        lines.append((fees["id"], fee, 0))
        lines.append((wallet_ledger, 0, fee))
        return JournalPlan("fee", fee, lines)

    raise JournalMappingError(
        f"event type {output.event_type!r} is not directly mappable; "
        "wallet_transfer uses create_transfer and reversal uses reverse_transaction"
    )


def cash_financial_account(env: LedgerEnv) -> dict | None:
    """The owner's active physical-cash financial account, if exactly one."""
    row = env.execute(
        """
        SELECT fa.id, fa.owner_id, fa.ledger_account_id, fa.name, fa.provider,
               fa.account_type, fa.currency, fa.is_active, fa.ingestion_enabled
        FROM financial_accounts fa
        WHERE fa.account_type = 'cash' AND fa.is_active = true
        ORDER BY fa.created_at
        """
    ).fetchone()
    if row is None:
        return None
    keys = (
        "id", "owner_id", "ledger_account_id", "name", "provider",
        "account_type", "currency", "is_active", "ingestion_enabled",
    )
    return dict(zip(keys, row))
