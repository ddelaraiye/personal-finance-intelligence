"""Ingestion pipeline service (INGESTION_SPEC section 3, steps 1-12).

Owns the full message lifecycle against the database:

  filter -> persist source_message (fingerprint dedup) -> parse ->
  persist parser_run -> route: post / review / non-financial ->
  provenance on transactions and parser runs.

Transaction-boundary contract: the service NEVER commits. The caller owns
the transaction boundary (a test rollback or a production unit of work), so
each pipeline stage is atomic with the caller's transaction.

Duplicate detection is two-layered (AT-030):
  1. content fingerprint: UNIQUE (owner_id, provider, source_fingerprint) on
     source_messages -- the same message can only be persisted once;
  2. provider reference: UNIQUE (owner_id, external_reference) on posted
     transactions -- the same provider event cannot post twice even if it
     arrives through a different capture path or reworded message.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from psycopg.types.json import Json

from app.ingestion import journals
from app.ingestion.filters import classify_candidate
from app.ingestion.models import CandidateMessage, IngestOutcome, ParserOutput
from app.ingestion.parsers import parse_candidate
from app.ledger import (
    LedgerEnv,
    create_financial_account,
    create_transaction,
    create_transfer,
    post_transaction,
    reverse_transaction,
)

# Event types that parse successfully but must never touch the ledger.
NON_FINANCIAL_EVENTS = frozenset({"balance_notification", "failed_transaction"})


class ApprovalError(ValueError):
    """The review item cannot be approved as asked (caller error)."""


def _redact_preview(body: str, keep: int = 80) -> str:
    """Redacted preview of a payload for queue display.

    Digit runs of length >= 4 (phones, references, balances) are masked;
    the preview is also truncated. Section 7 of INGESTION_SPEC: never leak
    phone numbers, references or balances in places not restricted to the
    raw payload column.
    """
    flat = re.sub(r"\s+", " ", (body or "").strip())
    masked = re.sub(r"\d{4,}", "\u00b7\u00b7\u00b7\u00b7", flat)
    return masked[:keep]


class IngestionService:
    """Owner-scoped ingestion pipeline operations (RLS context required)."""

    def __init__(self, env: LedgerEnv) -> None:
        self.env = env
        self.conn = env.conn

    # ------------------------------------------------------------------
    # Wallet identity (explicit user mapping, INGESTION_SPEC section 1)
    # ------------------------------------------------------------------

    def bind_external_key(self, financial_account_id: uuid.UUID | str, external_key: str | None) -> dict:
        """Bind (or clear) the provider-side wallet identifier of an account."""
        if external_key is not None and (not external_key.strip()):
            raise ValueError("external_key must be a non-empty identifier or None")
        row = self.env.execute(
            """
            UPDATE financial_accounts
            SET external_key = %s
            WHERE id = %s
            RETURNING id, owner_id, ledger_account_id, name, provider,
                      account_type, currency, is_active, ingestion_enabled, external_key
            """,
            (external_key, str(financial_account_id)),
        ).fetchone()
        if row is None:
            raise LookupError("financial account not found (or not visible for owner)")
        keys = (
            "id", "owner_id", "ledger_account_id", "name", "provider",
            "account_type", "currency", "is_active", "ingestion_enabled",
            "external_key",
        )
        return dict(zip(keys, row))

    def resolve_wallet(self, candidate_account_key: str | None) -> dict | None:
        """Resolve a provider-side wallet identifier to an active account."""
        if not candidate_account_key:
            return None
        row = self.env.execute(
            """
            SELECT fa.id, fa.owner_id, fa.ledger_account_id, fa.name, fa.provider,
                   fa.account_type, fa.currency, fa.is_active, fa.ingestion_enabled
            FROM financial_accounts fa
            WHERE fa.external_key = %s AND fa.is_active = true
            """,
            (candidate_account_key,),
        ).fetchone()
        if row is None:
            return None
        keys = (
            "id", "owner_id", "ledger_account_id", "name", "provider",
            "account_type", "currency", "is_active", "ingestion_enabled",
        )
        return dict(zip(keys, row))

    # ------------------------------------------------------------------
    # Pipeline entry point
    # ------------------------------------------------------------------

    def ingest_message(self, message: CandidateMessage) -> IngestOutcome:
        """Run one candidate message through the pipeline.

        Returns an IngestOutcome describing what happened. OTP and unrelated
        messages are excluded BEFORE any persistence (nothing is stored).
        """
        classification = classify_candidate(message)
        if classification in ("otp", "unrelated"):
            return IngestOutcome(
                status="excluded",
                detail={
                    "classification": classification,
                    "reason": "OTP-like and unrelated messages are never collected "
                    "(INGESTION_SPEC section 7)",
                },
            )

        message_id = self._persist_message(message)
        if message_id is None:
            return self._duplicate_message_outcome(message)

        output = parse_candidate(message)
        run_id = self._persist_parser_run(message_id, output)

        if output.requires_review:
            self._set_message_status(message_id, "needs_review")
            return IngestOutcome(
                status="needs_review",
                source_message_id=str(message_id),
                parser_run_id=str(run_id),
                detail={"event_type": output.event_type, "notes": output.notes},
            )

        if output.event_type in NON_FINANCIAL_EVENTS:
            # Parsed fine, but there is no financial event to record
            # (AT-033: a balance notification is not income).
            wallet = self.resolve_wallet(output.candidate_account_key)
            self.env.execute(
                "UPDATE source_messages SET processing_status = 'ignored', "
                "candidate_account_id = COALESCE(%s, candidate_account_id) WHERE id = %s",
                (str(wallet["id"]) if wallet else None, str(message_id)),
            )
            return IngestOutcome(
                status="non_financial_event",
                source_message_id=str(message_id),
                parser_run_id=str(run_id),
                detail={"event_type": output.event_type, "posting": "none"},
            )

        wallet = self.resolve_wallet(output.candidate_account_key)
        if wallet is None:
            # Identity unresolved at post time: force the run into review
            # (AT-036) and keep run/message consistent with the queue view.
            forced = output
            forced.requires_review = True
            forced.notes.append("wallet identity unresolved at post time")
            self.env.execute(
                "UPDATE parser_runs SET requires_review = true, result = %s "
                "WHERE id = %s",
                (Json(forced.to_result()), str(run_id)),
            )
            self._set_message_status(message_id, "needs_review")
            return IngestOutcome(
                status="needs_review",
                source_message_id=str(message_id),
                parser_run_id=str(run_id),
                detail={"reason": "wallet identity unresolved"},
            )

        return self._post_parsed_output(message_id, run_id, output, wallet)

    # ------------------------------------------------------------------
    # Review workflow
    # ------------------------------------------------------------------

    def review_queue(self) -> list[dict[str, Any]]:
        """Pending review items for the current owner (RLS via the view)."""
        rows = self.env.execute(
            """
            SELECT parser_run_id, source_message_id, provider, received_at,
                   redacted_preview, parser_name, parser_version, confidence,
                   result, parsed_at
            FROM ingestion_review_queue
            ORDER BY parsed_at
            """
        ).fetchall()
        keys = (
            "parser_run_id", "source_message_id", "provider", "received_at",
            "redacted_preview", "parser_name", "parser_version", "confidence",
            "result", "parsed_at",
        )
        return [dict(zip(keys, r)) for r in rows]

    def approve(
        self,
        parser_run_id: uuid.UUID | str,
        *,
        account_id: uuid.UUID | str | None = None,
        original_transaction_id: uuid.UUID | str | None = None,
        note: str | None = None,
    ) -> IngestOutcome:
        """Approve a pending review item and post it.

        account_id binds the wallet identity when it was ambiguous at parse
        time; original_transaction_id binds the reversal target when the
        original reference cannot be resolved. Raises ApprovalError when the
        item cannot be approved as asked.
        """
        run = self._get_run(parser_run_id)
        if not run["requires_review"] or run["review_status"] != "pending":
            raise ApprovalError("only pending review items can be approved")
        output = ParserOutput.from_result(dict(run["result"]))
        if output.event_type == "unknown":
            raise ApprovalError(
                "an unknown message cannot be approved into a posting; reject it instead"
            )

        wallet = None
        if account_id is not None:
            wallet = self._get_financial_account(account_id)
        else:
            wallet = self.resolve_wallet(output.candidate_account_key)
        if wallet is None:
            raise ApprovalError(
                "wallet identity is still unresolved; pass account_id to bind it"
            )

        outcome = self._post_parsed_output(
            run["source_message_id"],
            run["id"],
            output,
            wallet,
            original_transaction_id=original_transaction_id,
        )
        if note:
            self.env.execute(
                "UPDATE parser_runs SET review_note = %s WHERE id = %s",
                (note, str(run["id"])),
            )
        if outcome.status == "needs_review":
            raise ApprovalError(
                "approval did not result in a posting: " + str(outcome.detail)
            )
        return outcome

    def reject(self, parser_run_id: uuid.UUID | str, *, note: str | None = None) -> IngestOutcome:
        """Reject a pending review item; no ledger effect, message ignored."""
        run = self._get_run(parser_run_id)
        if not run["requires_review"] or run["review_status"] != "pending":
            raise ApprovalError("only pending review items can be rejected")
        self.env.execute(
            "UPDATE parser_runs SET review_status = 'rejected', review_note = %s, "
            "reviewed_at = now() WHERE id = %s",
            (note, str(run["id"])),
        )
        self._set_message_status(run["source_message_id"], "ignored")
        return IngestOutcome(
            status="rejected",
            source_message_id=str(run["source_message_id"]),
            parser_run_id=str(run["id"]),
            detail={"note": note},
        )

    # ------------------------------------------------------------------
    # Internal pipeline stages
    # ------------------------------------------------------------------

    def _persist_message(self, message: CandidateMessage) -> uuid.UUID | None:
        """Insert the source message; None means the fingerprint already exists."""
        row = self.env.execute(
            """
            INSERT INTO source_messages (
                owner_id, provider, source_fingerprint, received_at,
                protected_payload, redacted_preview, processing_status
            )
            VALUES (%s, %s, %s, COALESCE(%s::timestamptz, now()), %s, %s, 'received')
            ON CONFLICT (owner_id, provider, source_fingerprint) DO NOTHING
            RETURNING id
            """,
            (
                str(self.env.owner_id),
                message.provider,
                message.fingerprint(),
                message.received_at,
                message.body,
                _redact_preview(message.body),
            ),
        ).fetchone()
        return row[0] if row else None

    def _duplicate_message_outcome(self, message: CandidateMessage) -> IngestOutcome:
        row = self.env.execute(
            """
            SELECT sm.id, sm.processing_status, t.id
            FROM source_messages sm
            LEFT JOIN transaction_sources ts
              ON ts.owner_id = sm.owner_id AND ts.source_type = 'sms'
             AND ts.source_key = sm.id::text
            LEFT JOIN transactions t
              ON t.owner_id = ts.owner_id AND t.id = ts.transaction_id
            WHERE sm.provider = %s AND sm.source_fingerprint = %s
            """,
            (message.provider, message.fingerprint()),
        ).fetchone()
        detail: dict[str, Any] = {"existing_status": row[1] if row else None}
        if row and row[2]:
            detail["existing_transaction_id"] = str(row[2])
        return IngestOutcome(
            status="duplicate",
            source_message_id=str(row[0]) if row else None,
            detail=detail,
        )

    def _persist_parser_run(self, message_id: uuid.UUID, output: ParserOutput) -> uuid.UUID:
        run_status = "rejected" if output.event_type == "unknown" else "success"
        row = self.env.execute(
            """
            INSERT INTO parser_runs (
                owner_id, source_message_id, parser_name, parser_version,
                result, confidence, requires_review, run_status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                str(self.env.owner_id),
                str(message_id),
                "mtn_sms",
                output.parser_version,
                Json(output.to_result()),
                output.confidence,
                output.requires_review,
                run_status,
            ),
        ).fetchone()
        return row[0]

    def _post_parsed_output(
        self,
        message_id: uuid.UUID,
        run_id: uuid.UUID,
        output: ParserOutput,
        wallet: dict,
        original_transaction_id: uuid.UUID | str | None = None,
    ) -> IngestOutcome:
        """Post a validated, resolved event; records provenance everywhere."""

        # Layer-2 dedup: the provider reference may already have posted via a
        # different message (different fingerprint, same event).
        if output.provider_reference:
            existing = self._transaction_by_reference(output.provider_reference)
            if existing:
                self._set_message_status(message_id, "parsed")
                return IngestOutcome(
                    status="duplicate_event",
                    source_message_id=str(message_id),
                    parser_run_id=str(run_id),
                    transaction_id=str(existing["id"]),
                    detail={"duplicate_of": str(existing["id"])},
                )

        if output.event_type == "reversal":
            return self._post_reversal(
                message_id, run_id, output, wallet, original_transaction_id
            )

        if output.event_type == "wallet_transfer":
            return self._post_wallet_transfer(message_id, run_id, output, wallet)

        cash = None
        if output.event_type in ("cash_withdrawal", "cash_deposit"):
            cash = journals.cash_financial_account(self.env)
        plan = journals.build_journal_plan(self.env, output, wallet, cash)

        transaction_id = create_transaction(
            self.conn,
            plan.transaction_type,
            plan.lines,
            plan.amount_minor,
            description=self._description(output),
            occurred_at=output.occurred_at,
            external_reference=output.provider_reference,
            status="draft",
            currency=output.currency or "GHS",
            metadata=self._metadata(message_id, run_id, output),
        )
        post_transaction(self.conn, transaction_id)
        self._record_provenance(message_id, run_id, transaction_id, wallet)
        return IngestOutcome(
            status="posted",
            source_message_id=str(message_id),
            parser_run_id=str(run_id),
            transaction_id=str(transaction_id),
            detail={"event_type": output.event_type},
        )

    def _post_wallet_transfer(
        self, message_id: uuid.UUID, run_id: uuid.UUID, output: ParserOutput, wallet: dict
    ) -> IngestOutcome:
        destination = self.resolve_wallet(output.counterparty)
        if destination is None:
            forced = output
            forced.requires_review = True
            forced.notes.append("transfer destination wallet unresolved")
            self.env.execute(
                "UPDATE parser_runs SET requires_review = true, result = %s WHERE id = %s",
                (Json(forced.to_result()), str(run_id)),
            )
            self._set_message_status(message_id, "needs_review")
            return IngestOutcome(
                status="needs_review",
                source_message_id=str(message_id),
                parser_run_id=str(run_id),
                detail={"reason": "transfer destination wallet unresolved"},
            )
        transaction_id = create_transfer(
            self.conn,
            wallet["id"],
            destination["id"],
            output.amount_minor,
            description=self._description(output),
            external_reference=output.provider_reference,
            occurred_at=output.occurred_at,
        )
        # Provenance lives in transaction_sources + parser_runs
        # (resulting_transaction_id); posted transaction facts are immutable
        # so metadata cannot be merged after posting.
        self._record_provenance(message_id, run_id, transaction_id, wallet)
        return IngestOutcome(
            status="posted",
            source_message_id=str(message_id),
            parser_run_id=str(run_id),
            transaction_id=str(transaction_id),
            detail={"event_type": "wallet_transfer"},
        )

    def _post_reversal(
        self,
        message_id: uuid.UUID,
        run_id: uuid.UUID,
        output: ParserOutput,
        wallet: dict,
        original_transaction_id: uuid.UUID | str | None,
    ) -> IngestOutcome:
        original = None
        if original_transaction_id is not None:
            original = self._transaction_by_id(original_transaction_id)
        elif output.reverses_provider_reference:
            original = self._transaction_by_reference(output.reverses_provider_reference)
        if original is None or original["status"] != "posted":
            forced = output
            forced.requires_review = True
            forced.notes.append("reversal target not resolvable to a posted transaction")
            self.env.execute(
                "UPDATE parser_runs SET requires_review = true, result = %s WHERE id = %s",
                (Json(forced.to_result()), str(run_id)),
            )
            self._set_message_status(message_id, "needs_review")
            return IngestOutcome(
                status="needs_review",
                source_message_id=str(message_id),
                parser_run_id=str(run_id),
                detail={"reason": "reversal target not resolvable"},
            )
        if original.get("reversed_by_transaction_id"):
            forced = output
            forced.requires_review = True
            forced.notes.append("reversal target already reversed")
            self.env.execute(
                "UPDATE parser_runs SET requires_review = true, result = %s WHERE id = %s",
                (Json(forced.to_result()), str(run_id)),
            )
            self._set_message_status(message_id, "needs_review")
            return IngestOutcome(
                status="needs_review",
                source_message_id=str(message_id),
                parser_run_id=str(run_id),
                detail={"reason": "reversal target already reversed"},
            )

        transaction_id = reverse_transaction(
            self.conn,
            original["id"],
            f"Ingestion reversal of provider reference {output.reverses_provider_reference}",
        )
        # Provenance lives in transaction_sources + parser_runs; the reversal
        # carries reason/reversal_of metadata from reverse_transaction itself.
        self._record_provenance(message_id, run_id, transaction_id, wallet)
        return IngestOutcome(
            status="posted",
            source_message_id=str(message_id),
            parser_run_id=str(run_id),
            transaction_id=str(transaction_id),
            detail={"event_type": "reversal", "reverses": str(original["id"])},
        )

    # ------------------------------------------------------------------
    # Small persistence helpers
    # ------------------------------------------------------------------

    def _record_provenance(
        self, message_id: uuid.UUID, run_id: uuid.UUID, transaction_id: uuid.UUID, wallet: dict
    ) -> None:
        self.env.execute(
            """
            INSERT INTO transaction_sources (owner_id, transaction_id, source_type, source_key)
            VALUES (%s, %s, 'sms', %s)
            """,
            (str(self.env.owner_id), str(transaction_id), str(message_id)),
        )
        self.env.execute(
            """
            UPDATE parser_runs
            SET review_status = 'approved', reviewed_at = now(),
                resulting_transaction_id = %s
            WHERE id = %s
            """,
            (str(transaction_id), str(run_id)),
        )
        self.env.execute(
            "UPDATE source_messages SET processing_status = 'posted', "
            "candidate_account_id = %s WHERE id = %s",
            (str(wallet["id"]), str(message_id)),
        )

    def _set_message_status(self, message_id: uuid.UUID, status: str) -> None:
        self.env.execute(
            "UPDATE source_messages SET processing_status = %s WHERE id = %s",
            (status, str(message_id)),
        )

    def _transaction_by_reference(self, reference: str) -> dict | None:
        row = self.env.execute(
            """
            SELECT id, status, transaction_type, reversed_by_transaction_id
            FROM transactions
            WHERE external_reference = %s AND status IN ('posted', 'reversed')
            ORDER BY created_at
            LIMIT 1
            """,
            (reference,),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row[0],
            "status": row[1],
            "transaction_type": row[2],
            "reversed_by_transaction_id": row[3],
        }

    def _transaction_by_id(self, transaction_id: uuid.UUID | str) -> dict | None:
        row = self.env.execute(
            """
            SELECT id, status, transaction_type, reversed_by_transaction_id
            FROM transactions WHERE id = %s
            """,
            (str(transaction_id),),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row[0],
            "status": row[1],
            "transaction_type": row[2],
            "reversed_by_transaction_id": row[3],
        }

    def _get_run(self, parser_run_id: uuid.UUID | str) -> dict:
        row = self.env.execute(
            """
            SELECT pr.id, pr.source_message_id, pr.result, pr.confidence,
                   pr.requires_review, pr.review_status, pr.run_status
            FROM parser_runs pr WHERE pr.id = %s
            """,
            (str(parser_run_id),),
        ).fetchone()
        if row is None:
            raise LookupError("parser run not found (or not visible for owner)")
        keys = (
            "id", "source_message_id", "result", "confidence",
            "requires_review", "review_status", "run_status",
        )
        return dict(zip(keys, row))

    def _get_financial_account(self, account_id: uuid.UUID | str) -> dict:
        row = self.env.execute(
            """
            SELECT fa.id, fa.owner_id, fa.ledger_account_id, fa.name, fa.provider,
                   fa.account_type, fa.currency, fa.is_active, fa.ingestion_enabled
            FROM financial_accounts fa
            WHERE fa.id = %s AND fa.is_active = true
            """,
            (str(account_id),),
        ).fetchone()
        if row is None:
            raise LookupError(
                "financial account not found (or not visible/inactive for owner)"
            )
        keys = (
            "id", "owner_id", "ledger_account_id", "name", "provider",
            "account_type", "currency", "is_active", "ingestion_enabled",
        )
        return dict(zip(keys, row))

    def _description(self, output: ParserOutput) -> str:
        base = f"MTN {output.event_type}"
        if output.counterparty:
            base += f" - {output.counterparty}"
        return base

    def _metadata(
        self, message_id: uuid.UUID, run_id: uuid.UUID, output: ParserOutput
    ) -> dict[str, Any]:
        return {
            "ingestion": {
                "source_message_id": str(message_id),
                "parser_run_id": str(run_id),
                "parser_name": "mtn_sms",
                "parser_version": output.parser_version,
                "confidence": output.confidence,
                "event_type": output.event_type,
                "counterparty": output.counterparty,
            }
        }


def create_ingestion_enabled_account(
    env: LedgerEnv,
    name: str,
    provider: str,
    account_type: str,
    external_key: str | None = None,
    currency: str = "GHS",
) -> dict:
    """Create a financial account flagged for ingestion (wrapper over ledger)."""
    account = create_financial_account(
        env.conn,
        env.owner_id,
        name,
        provider,
        account_type,
        currency=currency,
        ingestion_enabled=True,
    )
    if external_key is not None:
        service = IngestionService(env)
        account = service.bind_external_key(account["id"], external_key)
    return account
