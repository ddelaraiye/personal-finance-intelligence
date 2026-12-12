-- Rollback for 001_initial_schema.sql
-- Drops all schema objects created by the forward migration.
--
-- NOTE: the pfi_app role is cluster-level (not per-database) and is NOT
-- dropped here. Remove it manually if no other database uses it:
--     DROP ROLE IF EXISTS pfi_app;

BEGIN;

DROP VIEW IF EXISTS financial_account_balances;

DROP TABLE IF EXISTS user_feedback CASCADE;
DROP TABLE IF EXISTS insight_evaluations CASCADE;
DROP TABLE IF EXISTS insights CASCADE;
DROP TABLE IF EXISTS prompt_configurations CASCADE;
DROP TABLE IF EXISTS prompt_versions CASCADE;
DROP TABLE IF EXISTS profile_snapshots CASCADE;
DROP TABLE IF EXISTS behavior_profiles CASCADE;
DROP TABLE IF EXISTS analysis_periods CASCADE;
DROP TABLE IF EXISTS behavior_observations CASCADE;
DROP TABLE IF EXISTS item_classifications CASCADE;
DROP TABLE IF EXISTS classification_labels CASCADE;
DROP TABLE IF EXISTS purchase_items CASCADE;
DROP TABLE IF EXISTS purchase_funding CASCADE;
DROP TABLE IF EXISTS purchase_records CASCADE;
DROP TABLE IF EXISTS parser_runs CASCADE;
DROP TABLE IF EXISTS source_messages CASCADE;
DROP TABLE IF EXISTS transaction_sources CASCADE;
DROP TABLE IF EXISTS journal_entries CASCADE;
DROP TABLE IF EXISTS transactions CASCADE;
DROP TABLE IF EXISTS transaction_categories CASCADE;
DROP TABLE IF EXISTS financial_accounts CASCADE;
DROP TABLE IF EXISTS ledger_accounts CASCADE;
DROP TABLE IF EXISTS app_profiles CASCADE;

DROP FUNCTION IF EXISTS set_owner_context(uuid);
DROP FUNCTION IF EXISTS seed_default_categories(uuid);
DROP FUNCTION IF EXISTS seed_default_chart_of_accounts(uuid);
DROP FUNCTION IF EXISTS create_financial_account(uuid, text, text, text, char, boolean, boolean);
DROP FUNCTION IF EXISTS create_transfer(uuid, uuid, uuid, bigint, timestamptz, text, text);
DROP FUNCTION IF EXISTS reverse_transaction(uuid, uuid, text);
DROP FUNCTION IF EXISTS post_transaction(uuid, uuid);
DROP FUNCTION IF EXISTS enforce_posted_transaction_balances();
DROP FUNCTION IF EXISTS guard_posted_transaction_mutation();
DROP FUNCTION IF EXISTS guard_posted_journal_mutation();
DROP FUNCTION IF EXISTS guard_ledger_account_currency_change();
DROP FUNCTION IF EXISTS guard_financial_account_currency();

-- NOTE: schema_migrations is runner bookkeeping, not part of this
-- migration; it is intentionally kept so the migration runner's history
-- stays consistent after a rollback.

COMMIT;
