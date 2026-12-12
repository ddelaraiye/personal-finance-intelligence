"""Ingestion pipeline models.

`ParserOutput` implements the parser output contract from INGESTION_SPEC
section 4: provider, candidate account key, event type, amount/fee split in
minor units, currency, timestamps, provider reference, counterparty,
completion status, confidence, review flag and parser version. Unknown or
ambiguous values stay None -- they are never silently fabricated (section 6).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any


# Event types from INGESTION_SPEC section 5. These are the only values a
# parser may emit; anything else is a programming error, not a data problem.
EVENT_TYPES = frozenset(
    {
        "money_received",
        "money_sent",
        "merchant_payment",
        "wallet_transfer",
        "cash_withdrawal",
        "cash_deposit",
        "transaction_fee",
        "reversal",
        "failed_transaction",
        "balance_notification",
        "unknown",
    }
)


@dataclass(frozen=True)
class CandidateMessage:
    """A candidate message as delivered by a capture adapter.

    The adapter layer is deliberately OS-neutral (INGESTION_SPEC section 2):
    it only promises provider, sender identifier, raw text body and the time
    the capture layer received the message. Nothing here assumes Android SMS
    specifically.
    """

    provider: str
    sender: str
    body: str
    received_at: str | None = None  # ISO 8601; None means unknown capture time

    def fingerprint(self) -> str:
        """Stable content fingerprint for deduplication.

        Covers provider, sender and whitespace-normalised body. Arrival time
        is deliberately excluded: the same message re-delivered later (replay,
        backfill, second capture path) must still deduplicate. Identical
        bodies that differ only by embedded timestamp/reference are still
        distinguished, because those are part of the body.
        """
        normalised = re.sub(r"\s+", " ", self.body.strip())
        payload = f"{self.provider}|{self.sender}|{normalised}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class ParserOutput:
    """Parser output contract (INGESTION_SPEC section 4)."""

    provider: str
    candidate_account_key: str | None = None
    event_type: str = "unknown"
    amount_minor: int | None = None
    fee_minor: int = 0
    currency: str | None = None
    occurred_at: str | None = None  # ISO 8601, or None when unknown
    provider_reference: str | None = None
    counterparty: str | None = None
    status: str = "unknown"  # 'completed' | 'failed' | 'unknown'
    reverses_provider_reference: str | None = None
    confidence: float = 0.0
    requires_review: bool = True
    parser_version: str = ""
    notes: list[str] = field(default_factory=list)

    def to_result(self) -> dict[str, Any]:
        """Serialise for parser_runs.result (jsonb); the contract fields only."""
        return {
            "provider": self.provider,
            "candidate_account_key": self.candidate_account_key,
            "event_type": self.event_type,
            "amount_minor": self.amount_minor,
            "fee_minor": self.fee_minor,
            "currency": self.currency,
            "occurred_at": self.occurred_at,
            "provider_reference": self.provider_reference,
            "counterparty": self.counterparty,
            "status": self.status,
            "reverses_provider_reference": self.reverses_provider_reference,
            "confidence": self.confidence,
            "requires_review": self.requires_review,
            "parser_version": self.parser_version,
            "notes": list(self.notes),
        }

    @classmethod
    def from_result(cls, result: dict[str, Any]) -> "ParserOutput":
        """Rebuild from a persisted parser_runs.result jsonb value."""
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in result.items() if k in known})


@dataclass
class IngestOutcome:
    """What the pipeline did with one candidate message.

    status is one of:
      excluded            -- OTP/unrelated message; nothing was persisted
      duplicate           -- same fingerprint already ingested; no new event
      duplicate_event     -- same provider reference already posted; no new event
      non_financial_event -- parsed but intentionally not a ledger event
                             (balance notification, failed transaction)
      needs_review        -- queued for user review; no posting
      posted              -- transaction created and posted
    """

    status: str
    source_message_id: str | None = None
    parser_run_id: str | None = None
    transaction_id: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)
