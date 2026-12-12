"""Synthetic MTN MoMo SMS parser (development fixtures only).

The grammar below is SYNTHETIC and documented here in full. Per
INGESTION_SPEC section 8, real MTN wording must NOT be inferred from
guesswork; production patterns require a verified set of redacted samples
(future work). Everything this parser accepts matches the fixture grammar
exactly; anything else is returned as event_type='unknown' with
requires_review=True (never silently fabricated, section 6).

Fixture grammar (all messages sent by sender 'MTNMoMo', times UTC):

    MoMo Payment Confirmed. GHS 25.50 paid to SPACEFOOD on
    2026-12-01 10:30:00. Ref: 2601000001. Wallet: 0555000001.
    Fee: GHS 0.00. Balance: GHS 974.50.
        -> merchant_payment (amount to counterparty; optional Fee component)

    MoMo Credit Confirmed. GHS 500.00 received from AMA on
    2026-12-01 09:00:00. Ref: 2601000002. Wallet: 0555000002.
    Balance: GHS 1500.00.
        -> money_received

    MoMo Transfer Confirmed. GHS 100.00 sent to wallet 0555000002 on
    2026-12-01 11:00:00. Ref: 2601000003. Wallet: 0555000001.
    Balance: GHS 874.50.
        -> wallet_transfer (counterparty wallet = destination identifier)

    MoMo Cash Out Confirmed. GHS 100.00 withdrawn at KIOSK on
    2026-12-01 12:00:00. Ref: 2601000004. Wallet: 0555000001.
    Fee: GHS 1.00. Balance: GHS 773.50.
        -> cash_withdrawal (principal + separate Fee component, AT-034)

    MoMo Cash In Confirmed. GHS 50.00 deposited at KIOSK on
    2026-12-01 13:00:00. Ref: 2601000005. Wallet: 0555000001.
    Balance: GHS 823.50.
        -> cash_deposit

    MoMo Balance Notification. Available balance: GHS 974.50 as of
    2026-12-01 12:00:00. Wallet: 0555000001.
        -> balance_notification (no amount moves; never income, AT-033)

    MoMo Reversal Confirmed. GHS 25.50 reversed for transaction
    Ref: 2601000001 on 2026-12-01 14:00:00. Ref: 2601000099.
    Wallet: 0555000001.
        -> reversal (reverses_provider_reference = original Ref, AT-037)

    MoMo Transaction Failed. GHS 300.00 payment to SPACEFOOD failed on
    2026-12-01 15:00:00. Ref: 2601000077. Wallet: 0555000001.
    Reason: Insufficient balance.
        -> failed_transaction (no ledger effect)

Amounts are parsed with Decimal and converted to integer minor units; a
value with more than two decimal places cannot be represented exactly and
sends the message to review rather than rounding (AT-020 spirit: no float
drift, no fabricated precision).

Confidence is deterministic, driven by which identifying fields matched:
  0.97 wallet + reference + timestamp all present
  0.90 reference + wallet present, timestamp missing/unknown
  0.70 reference missing (dedup only via fingerprint)      -> review
  0.55 wallet identifier missing (identity unresolved)     -> review
  0.30 body from a financial sender matching no known grammar -> unknown
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from app.ingestion.models import CandidateMessage, ParserOutput

PARSER_NAME = "mtn_sms"
PARSER_VERSION = "mtn_sms_v0"

# GHS amount with exactly two decimals in the fixture grammar.
_AMOUNT = r"GHS\s(\d+\.\d{2})"
_REF = r"Ref:\s*([A-Za-z0-9]+)"
_WALLET = r"Wallet:\s*(\d+)"
_FEE = r"Fee:\s*" + _AMOUNT
_STAMP = r"on\s(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})"

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("merchant_payment", re.compile(r"^MoMo Payment Confirmed\. " + _AMOUNT + r" paid to (.+?) " + _STAMP + r"\. " + _REF + r"\. Wallet: (\d+)\.(?: Fee: " + _AMOUNT + r"\.)?(?: Balance: GHS \d+\.\d{2}\.)?$")),
    ("money_received", re.compile(r"^MoMo Credit Confirmed\. " + _AMOUNT + r" received from (.+?) " + _STAMP + r"\. " + _REF + r"\. Wallet: (\d+)\. Balance: GHS \d+\.\d{2}\.$")),
    ("wallet_transfer", re.compile(r"^MoMo Transfer Confirmed\. " + _AMOUNT + r" sent to wallet (\d+) " + _STAMP + r"\. " + _REF + r"\. Wallet: (\d+)\. Balance: GHS \d+\.\d{2}\.$")),
    ("cash_withdrawal", re.compile(r"^MoMo Cash Out Confirmed\. " + _AMOUNT + r" withdrawn at (.+?) " + _STAMP + r"\. " + _REF + r"\. Wallet: (\d+)\. Fee: " + _AMOUNT + r"\. Balance: GHS \d+\.\d{2}\.$")),
    ("cash_deposit", re.compile(r"^MoMo Cash In Confirmed\. " + _AMOUNT + r" deposited at (.+?) " + _STAMP + r"\. " + _REF + r"\. Wallet: (\d+)\. Balance: GHS \d+\.\d{2}\.$")),
    ("balance_notification", re.compile(r"^MoMo Balance Notification\. Available balance: GHS \d+\.\d{2} as of (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\. Wallet: (\d+)\.$")),
    ("reversal", re.compile(r"^MoMo Reversal Confirmed\. " + _AMOUNT + r" reversed for transaction " + _REF + " " + _STAMP + r"\. " + _REF + r"\. Wallet: (\d+)\.$")),
    ("failed_transaction", re.compile(r"^MoMo Transaction Failed\. " + _AMOUNT + r" payment to (.+?) failed " + _STAMP + r"\. " + _REF + r"\. Wallet: (\d+)\. Reason: (.+)\.$")),
)

_FAILED = _PATTERNS[-1][1]


def _minor_units(text: str, notes: list[str]) -> int | None:
    """Convert a two-decimal GHS amount string to integer minor units."""
    try:
        value = Decimal(text)
    except InvalidOperation:  # pragma: no cover - regex guarantees shape
        notes.append(f"unparseable amount {text!r}")
        return None
    minor = value * 100
    if minor != minor.to_integral_value():  # pragma: no cover - regex guarantees 2dp
        notes.append(f"amount {text!r} exceeds two decimal places; not representable exactly")
        return None
    return int(minor)


def _stamp_to_iso(text: str) -> str:
    """Fixture timestamps are UTC wall-clock; make the offset explicit."""
    return text.replace(" ", "T") + "+00:00"


def parse_message(message: CandidateMessage) -> ParserOutput:
    """Parse one synthetic MTN MoMo fixture message."""
    body = re.sub(r"\s+", " ", (message.body or "").strip())
    notes: list[str] = []

    for event_type, pattern in _PATTERNS:
        match = pattern.match(body)
        if not match:
            continue

        output = ParserOutput(
            provider="MTN",
            event_type=event_type,
            currency="GHS",
            parser_version=PARSER_VERSION,
            notes=notes,
        )
        groups = match.groups()

        if event_type == "balance_notification":
            # No amount moves; never income, never review-worthy on its own.
            output.occurred_at = _stamp_to_iso(groups[0])
            output.candidate_account_key = groups[1]
            output.status = "completed"
            output.amount_minor = None
            output.confidence = 0.95
            output.requires_review = False
            return output

        if event_type == "failed_transaction":
            output.amount_minor = _minor_units(groups[0], notes)
            output.counterparty = groups[1]
            output.occurred_at = _stamp_to_iso(groups[2])
            output.provider_reference = groups[3]
            output.candidate_account_key = groups[4]
            output.status = "failed"
            output.notes.append(f"failure reason: {groups[5]}")
            output.confidence = 0.95
            output.requires_review = False
            return output

        if event_type == "reversal":
            # groups: (original amount, original ref, stamp, new ref, wallet)
            output.amount_minor = _minor_units(groups[0], notes)
            output.reverses_provider_reference = groups[1]
            output.occurred_at = _stamp_to_iso(groups[2])
            output.provider_reference = groups[3]
            output.candidate_account_key = groups[4]
            output.status = "completed"
            output.confidence = 0.97
            output.requires_review = False
            return output

        if event_type == "wallet_transfer":
            # groups: (amount, destination wallet, stamp, ref, own wallet)
            output.amount_minor = _minor_units(groups[0], notes)
            output.counterparty = groups[1]
            output.occurred_at = _stamp_to_iso(groups[2])
            output.provider_reference = groups[3]
            output.candidate_account_key = groups[4]
            output.status = "completed"
            output.confidence = 0.97
            output.requires_review = False
            return output

        # merchant_payment / money_received / cash_withdrawal / cash_deposit:
        # groups: (amount, counterparty/agent, stamp, ref, wallet[, fee])
        output.amount_minor = _minor_units(groups[0], notes)
        output.counterparty = groups[1]
        output.occurred_at = _stamp_to_iso(groups[2])
        output.provider_reference = groups[3]
        output.candidate_account_key = groups[4]
        if event_type == "cash_withdrawal":
            output.fee_minor = _minor_units(groups[5], notes) or 0
        elif event_type == "merchant_payment" and groups[5] is not None:
            output.fee_minor = _minor_units(groups[5], notes) or 0
        output.status = "completed"
        output.confidence = 0.97
        output.requires_review = False
        return output

    # Financial message, but the body matches no known grammar.
    return ParserOutput(
        provider="MTN",
        event_type="unknown",
        amount_minor=None,
        currency=None,
        status="unknown",
        confidence=0.30,
        requires_review=True,
        parser_version=PARSER_VERSION,
        notes=["body matched no known fixture grammar"],
    )
