-- Rollback for 003_purchase_behavioural.sql (Milestone 3).
-- Removes all purchase/behaviour enablements added on top of the
-- Milestone 1 schema; the underlying stub tables from 001 are retained.

BEGIN;

-- Views
DROP VIEW IF EXISTS expenditure_reconciliation;
DROP VIEW IF EXISTS purchase_reconciliation;

-- Triggers and their functions
DROP TRIGGER IF EXISTS trg_release_purchase_funding_on_reversal ON transactions;
DROP FUNCTION IF EXISTS release_purchase_funding_on_reversal();
DROP TRIGGER IF EXISTS trg_enforce_purchase_item_total ON purchase_items;
DROP FUNCTION IF EXISTS enforce_purchase_item_total();
DROP TRIGGER IF EXISTS trg_enforce_purchase_allocation_bounds ON purchase_records;
DROP FUNCTION IF EXISTS enforce_purchase_allocation_bounds();
DROP TRIGGER IF EXISTS trg_enforce_transaction_allocation_capacity ON purchase_funding;
DROP FUNCTION IF EXISTS enforce_transaction_allocation_capacity();
DROP TRIGGER IF EXISTS trg_guard_purchase_lifecycle ON purchase_records;
DROP FUNCTION IF EXISTS guard_purchase_lifecycle();

-- Controlled functions
DROP FUNCTION IF EXISTS cancel_purchase(uuid, uuid);
DROP FUNCTION IF EXISTS complete_purchase(uuid, uuid);
DROP FUNCTION IF EXISTS update_purchase(uuid, uuid, text, timestamptz, bigint, text, char(3));
DROP FUNCTION IF EXISTS create_purchase(uuid, text, timestamptz, bigint, char(3), text, text);
DROP FUNCTION IF EXISTS confirm_item_classification(uuid, uuid, uuid);
DROP FUNCTION IF EXISTS assign_item_classification(uuid, uuid, uuid, text, numeric);
DROP FUNCTION IF EXISTS seed_default_classification_labels(uuid);
DROP FUNCTION IF EXISTS release_purchase_funding(uuid, uuid, uuid, text);
DROP FUNCTION IF EXISTS allocate_purchase_funding(uuid, uuid, uuid, bigint);

DROP INDEX IF EXISTS uq_purchase_records_owner_source_key;
DROP INDEX IF EXISTS uq_purchase_funding_active_pair;
DROP INDEX IF EXISTS idx_purchase_funding_tx_active;

-- Restore the Milestone 1 stub constraint replaced by 003.
ALTER TABLE purchase_funding
    ADD CONSTRAINT purchase_funding_pkey PRIMARY KEY (owner_id, purchase_id, transaction_id);

-- Columns added by 003 (order: children first to avoid dependency issues)
ALTER TABLE item_classifications DROP COLUMN IF EXISTS confirmed_at;
ALTER TABLE purchase_funding
    DROP COLUMN IF EXISTS created_at,
    DROP COLUMN IF EXISTS released_at,
    DROP COLUMN IF EXISTS released_reason,
    DROP COLUMN IF EXISTS note;
ALTER TABLE purchase_records
    DROP COLUMN IF EXISTS status,
    DROP COLUMN IF EXISTS source_key;

COMMIT;
