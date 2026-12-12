-- Rollback for 002_acquisition_pipeline.
-- Drops everything migration 002 created; the schema_migrations bookkeeping
-- row is removed by the runner (app.db.rollback_migrations), and the table
-- itself is intentionally kept across rollbacks.

BEGIN;

DROP VIEW IF EXISTS ingestion_review_queue;

DROP INDEX IF EXISTS uq_transactions_owner_external_ref;
-- Restore the Milestone 1 lookup-only index.
CREATE INDEX idx_transactions_owner_external_ref
    ON transactions(owner_id, external_reference)
    WHERE external_reference IS NOT NULL;

DROP INDEX IF EXISTS uq_transaction_sources_owner_source_key;
DROP INDEX IF EXISTS idx_parser_runs_pending_review;

ALTER TABLE parser_runs DROP CONSTRAINT IF EXISTS fk_parser_runs_resulting_transaction;
ALTER TABLE parser_runs
    DROP COLUMN IF EXISTS resulting_transaction_id,
    DROP COLUMN IF EXISTS reviewed_at,
    DROP COLUMN IF EXISTS review_note,
    DROP COLUMN IF EXISTS review_status;

DROP INDEX IF EXISTS uq_financial_accounts_owner_external_key;
ALTER TABLE financial_accounts DROP COLUMN IF EXISTS external_key;

COMMIT;
