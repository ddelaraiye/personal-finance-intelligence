-- Personal Finance & Behavioural Intelligence System
-- Migration 002: Acquisition pipeline enablements (Milestone 2)
--
-- Turns the Milestone 1 schema-only acquisition tables into the working
-- ingestion pipeline substrate:
--   1. explicit wallet-identity mapping on financial accounts
--   2. review workflow columns on parser_runs (+ pending-review index)
--   3. idempotency keys for manual/import sources
--   4. DB-enforced provider-reference uniqueness for duplicate detection
--   5. ingestion_review_queue view for the review workflow
--
-- Apply with scripts/apply_migrations.py (tracks applied migrations in
-- schema_migrations). Rollback: 002_acquisition_pipeline.down.sql.

BEGIN;

-- ---------------------------------------------------------------------------
-- 1. Wallet identity mapping
-- ---------------------------------------------------------------------------
-- INGESTION_SPEC section 1: "Account identity must be resolved from actual
-- message structure, sender metadata, destination/recipient identifiers where
-- safe, or explicit user mapping. If ambiguous, queue for review."
-- external_key is the explicit user mapping: the provider-side wallet
-- identifier extracted from message structure (e.g. the MSISDN a fixture
-- message names as the transacting wallet). One external key maps to at most
-- one account per owner; an unresolved key queues the message for review.

ALTER TABLE financial_accounts ADD COLUMN external_key text;

CREATE UNIQUE INDEX uq_financial_accounts_owner_external_key
    ON financial_accounts(owner_id, external_key)
    WHERE external_key IS NOT NULL;

COMMENT ON COLUMN financial_accounts.external_key IS
    'Provider-side wallet identifier used to resolve message structure to this account (explicit user mapping; NULL when unmapped).';

-- ---------------------------------------------------------------------------
-- 2. Review workflow on parser_runs
-- ---------------------------------------------------------------------------
-- A parser run that requires review enters the queue as 'pending'; the user
-- either approves it (optionally binding the wallet identity that was
-- ambiguous at parse time) or rejects it. On approval the created
-- transaction is recorded in resulting_transaction_id.

ALTER TABLE parser_runs
    ADD COLUMN review_status text NOT NULL DEFAULT 'pending'
        CHECK (review_status IN ('pending', 'approved', 'rejected')),
    ADD COLUMN review_note text,
    ADD COLUMN reviewed_at timestamptz,
    ADD COLUMN resulting_transaction_id uuid;

ALTER TABLE parser_runs
    ADD CONSTRAINT fk_parser_runs_resulting_transaction
    FOREIGN KEY (owner_id, resulting_transaction_id)
    REFERENCES transactions(owner_id, id) ON DELETE RESTRICT;

CREATE INDEX idx_parser_runs_pending_review
    ON parser_runs(owner_id, created_at)
    WHERE review_status = 'pending' AND requires_review = true;

-- ---------------------------------------------------------------------------
-- 3. Idempotency keys for manual and import sources
-- ---------------------------------------------------------------------------
-- A client-supplied idempotency key (source_key) makes manual cash entries
-- and import batches safely retryable: the same key can never produce a
-- second provenance record, and the service layer treats a conflict as
-- "already recorded" instead of an error.

CREATE UNIQUE INDEX uq_transaction_sources_owner_source_key
    ON transaction_sources(owner_id, source_type, source_key)
    WHERE source_key IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 4. Provider-reference uniqueness (duplicate detection)
-- ---------------------------------------------------------------------------
-- Milestone 1 shipped a lookup-only index. Promote it to UNIQUE: the same
-- provider transaction reference must never produce two posted transactions
-- for one owner, regardless of the capture path (same message re-delivered,
-- or the same event observed through a different channel). Reversals carry a
-- NULL external_reference (see reverse_transaction), so they never collide.
-- Posted transactions cannot change external_reference (immutability guard),
-- so the reference is a stable dedup key once posted.

DROP INDEX IF EXISTS idx_transactions_owner_external_ref;

CREATE UNIQUE INDEX uq_transactions_owner_external_ref
    ON transactions(owner_id, external_reference)
    WHERE external_reference IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 5. Review queue view
-- ---------------------------------------------------------------------------
-- security_invoker so RLS applies to the querying role, consistent with the
-- Milestone 1 balance view. Unset owner context yields no rows (fail closed).

CREATE VIEW ingestion_review_queue
WITH (security_invoker = true) AS
SELECT
    pr.owner_id,
    pr.id AS parser_run_id,
    sm.id AS source_message_id,
    sm.provider,
    sm.received_at,
    sm.redacted_preview,
    pr.parser_name,
    pr.parser_version,
    pr.confidence,
    pr.result,
    pr.created_at AS parsed_at
FROM parser_runs pr
JOIN source_messages sm
  ON sm.owner_id = pr.owner_id AND sm.id = pr.source_message_id
WHERE pr.requires_review = true
  AND pr.review_status = 'pending'
  AND sm.processing_status = 'needs_review';

COMMENT ON VIEW ingestion_review_queue IS
    'Pending ingestion items awaiting user review. Rows appear here when a parser run requires review and has not been approved or rejected yet.';

GRANT SELECT ON ingestion_review_queue TO pfi_app;

COMMIT;
