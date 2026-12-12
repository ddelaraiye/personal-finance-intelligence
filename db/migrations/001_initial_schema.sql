-- Personal Finance & Behavioural Intelligence System
-- Migration 001: PostgreSQL accounting foundation
--
-- Amounts are integer minor units (pesewas for GHS). No floating point money.
-- Apply to a FRESH PostgreSQL database (PostgreSQL 15+ required for
-- security_invoker views; tested on PostgreSQL 18).
--
-- Based on the migration supplied in the engineering handoff package v0.1
-- (docs/spec/migrations/001_initial_schema.sql, preserved verbatim for
-- provenance). Deviations from the supplied file are enumerated in
-- docs/DECISIONS.md; the material additions are:
--   * fixed balance view (pending transactions no longer leak into balances)
--   * database-level deferred constraint trigger enforcing posted balance
--   * reversal, transfer and account-creation functions
--   * row level security + pfi_app role (owner isolation at the database layer)

BEGIN;

-- pgcrypto is optional since PostgreSQL 13: gen_random_uuid() is built in.
-- Some minimal/embedded distributions ship without contrib modules; do not
-- fail the migration when the extension is unavailable.
DO $$
BEGIN
    CREATE EXTENSION IF NOT EXISTS pgcrypto;
EXCEPTION
    WHEN OTHERS THEN
        RAISE NOTICE 'pgcrypto unavailable; using built-in gen_random_uuid() (SQLSTATE %)', SQLSTATE;
END $$;

-- ---------------------------------------------------------------------------
-- 1. Identity
-- ---------------------------------------------------------------------------

CREATE TABLE app_profiles (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name text,
    base_currency char(3) NOT NULL DEFAULT 'GHS',
    timezone text NOT NULL DEFAULT 'Africa/Accra',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- 2. Chart of accounts and financial accounts
-- ---------------------------------------------------------------------------

CREATE TABLE ledger_accounts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    code text NOT NULL,
    name text NOT NULL,
    account_type text NOT NULL CHECK (
        account_type IN ('asset','liability','equity','income','expense')
    ),
    normal_balance text NOT NULL CHECK (normal_balance IN ('debit','credit')),
    currency char(3) NOT NULL DEFAULT 'GHS',
    is_system boolean NOT NULL DEFAULT false,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, id),
    UNIQUE (owner_id, code, currency)
);

CREATE TABLE financial_accounts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    ledger_account_id uuid NOT NULL,
    name text NOT NULL,
    provider text NOT NULL CHECK (provider IN ('MTN','TELECEL','CASH','OTHER')),
    account_type text NOT NULL CHECK (
        account_type IN ('mobile_money','cash','bank','other')
    ),
    currency char(3) NOT NULL DEFAULT 'GHS',
    is_active boolean NOT NULL DEFAULT true,
    ingestion_enabled boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, id),
    UNIQUE (owner_id, ledger_account_id),
    FOREIGN KEY (owner_id, ledger_account_id)
        REFERENCES ledger_accounts(owner_id, id) ON DELETE RESTRICT
);

-- A financial account and its backing ledger account must share a currency.
CREATE OR REPLACE FUNCTION guard_financial_account_currency()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_ledger_currency char(3);
BEGIN
    SELECT currency INTO v_ledger_currency
    FROM ledger_accounts
    WHERE owner_id = NEW.owner_id AND id = NEW.ledger_account_id;

    IF v_ledger_currency IS DISTINCT FROM NEW.currency THEN
        RAISE EXCEPTION 'Financial account currency % must match ledger account currency %',
            NEW.currency, v_ledger_currency;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_guard_financial_account_currency
BEFORE INSERT OR UPDATE OF currency, ledger_account_id ON financial_accounts
FOR EACH ROW EXECUTE FUNCTION guard_financial_account_currency();

-- A ledger account currency cannot change once postings or financial
-- accounts exist in it (prevents silently corrupting recorded history).
CREATE OR REPLACE FUNCTION guard_ledger_account_currency_change()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_journal_count bigint;
    v_linked_accounts bigint;
BEGIN
    IF NEW.currency IS DISTINCT FROM OLD.currency THEN
        SELECT COUNT(*) INTO v_journal_count
        FROM journal_entries
        WHERE owner_id = NEW.owner_id AND ledger_account_id = NEW.id;
        IF v_journal_count > 0 THEN
            RAISE EXCEPTION 'Cannot change currency of ledger account % with existing journal entries', NEW.id;
        END IF;

        SELECT COUNT(*) INTO v_linked_accounts
        FROM financial_accounts
        WHERE owner_id = NEW.owner_id AND ledger_account_id = NEW.id;
        IF v_linked_accounts > 0 THEN
            RAISE EXCEPTION 'Cannot change currency of ledger account % linked to financial accounts', NEW.id;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_guard_ledger_account_currency_change
BEFORE UPDATE OF currency ON ledger_accounts
FOR EACH ROW EXECUTE FUNCTION guard_ledger_account_currency_change();

-- ---------------------------------------------------------------------------
-- 3. Categories
-- ---------------------------------------------------------------------------

CREATE TABLE transaction_categories (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    name text NOT NULL,
    category_type text NOT NULL CHECK (
        category_type IN ('income','expense','transfer','fee','adjustment','other')
    ),
    parent_id uuid,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, id),
    UNIQUE (owner_id, name),
    FOREIGN KEY (owner_id, parent_id)
        REFERENCES transaction_categories(owner_id, id) ON DELETE RESTRICT
);

-- ---------------------------------------------------------------------------
-- 4. Transactions and journal entries
-- ---------------------------------------------------------------------------

CREATE TABLE transactions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    transaction_type text NOT NULL CHECK (
        transaction_type IN (
            'income','expense','transfer','fee','refund','reversal',
            'cash_withdrawal','cash_deposit','adjustment','other'
        )
    ),
    status text NOT NULL DEFAULT 'draft' CHECK (
        status IN ('draft','pending','needs_review','posted','reversed','void')
    ),
    currency char(3) NOT NULL DEFAULT 'GHS',
    amount_minor bigint NOT NULL CHECK (amount_minor > 0),
    description text,
    category_id uuid,
    occurred_at timestamptz,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    external_reference text,
    transfer_group_id uuid,
    reverses_transaction_id uuid,
    reversed_by_transaction_id uuid,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, id),
    FOREIGN KEY (owner_id, category_id)
        REFERENCES transaction_categories(owner_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (owner_id, reverses_transaction_id)
        REFERENCES transactions(owner_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (owner_id, reversed_by_transaction_id)
        REFERENCES transactions(owner_id, id) ON DELETE RESTRICT
);

CREATE INDEX idx_transactions_owner_occurred
    ON transactions(owner_id, occurred_at DESC);
CREATE INDEX idx_transactions_owner_status
    ON transactions(owner_id, status);
-- Supports duplicate detection by provider reference (Milestone 2).
CREATE INDEX idx_transactions_owner_external_ref
    ON transactions(owner_id, external_reference)
    WHERE external_reference IS NOT NULL;

CREATE TABLE journal_entries (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL,
    transaction_id uuid NOT NULL,
    ledger_account_id uuid NOT NULL,
    currency char(3) NOT NULL DEFAULT 'GHS',
    debit_minor bigint NOT NULL DEFAULT 0 CHECK (debit_minor >= 0),
    credit_minor bigint NOT NULL DEFAULT 0 CHECK (credit_minor >= 0),
    memo text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (
        (debit_minor > 0 AND credit_minor = 0)
        OR
        (credit_minor > 0 AND debit_minor = 0)
    ),
    FOREIGN KEY (owner_id, transaction_id)
        REFERENCES transactions(owner_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (owner_id, ledger_account_id)
        REFERENCES ledger_accounts(owner_id, id) ON DELETE RESTRICT
);

CREATE INDEX idx_journal_owner_account
    ON journal_entries(owner_id, ledger_account_id);
CREATE INDEX idx_journal_transaction
    ON journal_entries(owner_id, transaction_id);

-- ---------------------------------------------------------------------------
-- 5. Controlled posting function
-- ---------------------------------------------------------------------------

-- Controlled posting: only draft / needs_review transactions can be posted,
-- and only when their journal entries are balanced, single-currency and
-- consistent with the transaction header. Returns the posted transaction id.
CREATE OR REPLACE FUNCTION post_transaction(p_owner_id uuid, p_transaction_id uuid)
RETURNS uuid
LANGUAGE plpgsql
AS $$
DECLARE
    v_status text;
    v_amount_minor bigint;
    v_header_currency char(3);
    v_debits bigint;
    v_credits bigint;
    v_line_count integer;
    v_currency_count integer;
    v_journal_currency char(3);
BEGIN
    SELECT status, amount_minor, currency
    INTO v_status, v_amount_minor, v_header_currency
    FROM transactions
    WHERE owner_id = p_owner_id AND id = p_transaction_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Transaction not found for owner';
    END IF;

    IF v_status NOT IN ('draft','needs_review') THEN
        RAISE EXCEPTION 'Only draft or needs_review transactions can be posted (current status: %)', v_status;
    END IF;

    SELECT
        COALESCE(SUM(debit_minor), 0),
        COALESCE(SUM(credit_minor), 0),
        COUNT(*),
        COUNT(DISTINCT currency),
        MIN(currency)
    INTO v_debits, v_credits, v_line_count, v_currency_count, v_journal_currency
    FROM journal_entries
    WHERE owner_id = p_owner_id AND transaction_id = p_transaction_id;

    IF v_line_count < 2 THEN
        RAISE EXCEPTION 'A posted transaction requires at least two journal entries (found %)', v_line_count;
    END IF;

    IF v_currency_count <> 1 OR v_journal_currency IS DISTINCT FROM v_header_currency THEN
        RAISE EXCEPTION 'All journal entries must use the transaction currency %', v_header_currency;
    END IF;

    IF v_debits <= 0 OR v_debits <> v_credits THEN
        RAISE EXCEPTION 'Journal entries are not balanced (debits %, credits %)', v_debits, v_credits;
    END IF;

    IF v_amount_minor <> v_debits THEN
        RAISE EXCEPTION 'Transaction header amount_minor (%) does not equal total journal debits (%)',
            v_amount_minor, v_debits;
    END IF;

    UPDATE transactions
    SET status = 'posted', updated_at = now()
    WHERE owner_id = p_owner_id AND id = p_transaction_id;

    RETURN p_transaction_id;
END;
$$;

-- ---------------------------------------------------------------------------
-- 6. Immutability of posted financial facts
-- ---------------------------------------------------------------------------

-- Prevent journal-line mutation after the parent transaction is posted.
CREATE OR REPLACE FUNCTION guard_posted_journal_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_owner uuid;
    v_tx uuid;
    v_status text;
BEGIN
    v_owner := COALESCE(NEW.owner_id, OLD.owner_id);
    v_tx := COALESCE(NEW.transaction_id, OLD.transaction_id);

    SELECT status INTO v_status
    FROM transactions
    WHERE owner_id = v_owner AND id = v_tx;

    IF v_status = 'posted' OR v_status = 'reversed' THEN
        RAISE EXCEPTION 'Journal entries for posted transactions are immutable; use a reversal';
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_guard_posted_journal_mutation
BEFORE INSERT OR UPDATE OR DELETE ON journal_entries
FOR EACH ROW EXECUTE FUNCTION guard_posted_journal_mutation();

CREATE OR REPLACE FUNCTION guard_posted_transaction_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status IN ('posted','reversed') THEN
            RAISE EXCEPTION 'Posted transactions cannot be deleted; use a reversal';
        END IF;
        RETURN OLD;
    END IF;

    IF OLD.status IN ('posted','reversed') THEN
        IF NEW.owner_id IS DISTINCT FROM OLD.owner_id
           OR NEW.transaction_type IS DISTINCT FROM OLD.transaction_type
           OR NEW.currency IS DISTINCT FROM OLD.currency
           OR NEW.amount_minor IS DISTINCT FROM OLD.amount_minor
           OR NEW.description IS DISTINCT FROM OLD.description
           OR NEW.occurred_at IS DISTINCT FROM OLD.occurred_at
           OR NEW.external_reference IS DISTINCT FROM OLD.external_reference
           OR NEW.metadata IS DISTINCT FROM OLD.metadata
           OR (NEW.status IS DISTINCT FROM OLD.status
               AND NOT (OLD.status = 'posted' AND NEW.status = 'reversed')) THEN
            RAISE EXCEPTION 'Posted transaction facts are immutable; use a reversal';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_guard_posted_transaction_mutation
BEFORE UPDATE OR DELETE ON transactions
FOR EACH ROW EXECUTE FUNCTION guard_posted_transaction_mutation();

-- Database-level backstop: whenever a transaction row is (or becomes)
-- posted/reversed, its journal entries MUST balance, use a single currency
-- matching the header, and sum to the header amount. A row-level CHECK
-- cannot enforce aggregate balance across journal rows, so this deferred
-- constraint trigger validates at COMMIT time -- even when application code
-- bypasses the controlled posting function and sets status directly.
CREATE OR REPLACE FUNCTION enforce_posted_transaction_balances()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_debits bigint;
    v_credits bigint;
    v_line_count integer;
    v_currency_count integer;
    v_journal_currency char(3);
BEGIN
    IF NEW.status NOT IN ('posted','reversed') THEN
        RETURN NEW;
    END IF;

    SELECT
        COALESCE(SUM(debit_minor), 0),
        COALESCE(SUM(credit_minor), 0),
        COUNT(*),
        COUNT(DISTINCT currency),
        MIN(currency)
    INTO v_debits, v_credits, v_line_count, v_currency_count, v_journal_currency
    FROM journal_entries
    WHERE owner_id = NEW.owner_id AND transaction_id = NEW.id;

    IF v_line_count < 2 THEN
        RAISE EXCEPTION 'Transaction % is marked % but has fewer than two journal entries',
            NEW.id, NEW.status;
    END IF;

    IF v_currency_count <> 1 OR v_journal_currency IS DISTINCT FROM NEW.currency THEN
        RAISE EXCEPTION 'Transaction % journal entries must use the transaction currency %',
            NEW.id, NEW.currency;
    END IF;

    IF v_debits <> v_credits THEN
        RAISE EXCEPTION 'Transaction % is marked % but journal entries are not balanced (debits %, credits %)',
            NEW.id, NEW.status, v_debits, v_credits;
    END IF;

    IF NEW.amount_minor <> v_debits THEN
        RAISE EXCEPTION 'Transaction % header amount_minor (%) does not equal total journal debits (%)',
            NEW.id, NEW.amount_minor, v_debits;
    END IF;

    RETURN NEW;
END;
$$;

CREATE CONSTRAINT TRIGGER trg_enforce_posted_transaction_balances
AFTER INSERT OR UPDATE ON transactions
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION enforce_posted_transaction_balances();

-- ---------------------------------------------------------------------------
-- 7. Reversals and transfers
-- ---------------------------------------------------------------------------

-- Reverse a posted transaction: create a linked reversal transaction with
-- opposite postings, post it, and mark the original as reversed. The
-- original transaction and its journal entries are never modified or
-- deleted. Returns the id of the new reversal transaction.
CREATE OR REPLACE FUNCTION reverse_transaction(
    p_owner_id uuid,
    p_original_transaction_id uuid,
    p_reason text DEFAULT NULL
)
RETURNS uuid
LANGUAGE plpgsql
AS $$
DECLARE
    v_orig transactions%ROWTYPE;
    v_reversal_id uuid;
BEGIN
    SELECT * INTO v_orig
    FROM transactions
    WHERE owner_id = p_owner_id AND id = p_original_transaction_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Original transaction not found for owner';
    END IF;

    IF v_orig.status <> 'posted' THEN
        RAISE EXCEPTION 'Only posted transactions can be reversed (current status: %)', v_orig.status;
    END IF;

    IF v_orig.reversed_by_transaction_id IS NOT NULL THEN
        RAISE EXCEPTION 'Transaction % has already been reversed', v_orig.id;
    END IF;

    INSERT INTO transactions (
        owner_id, transaction_type, status, currency, amount_minor,
        description, occurred_at, reverses_transaction_id, metadata
    ) VALUES (
        p_owner_id, 'reversal', 'draft', v_orig.currency, v_orig.amount_minor,
        COALESCE('Reversal: ' || v_orig.description, 'Reversal'),
        now(), v_orig.id,
        jsonb_build_object('reason', p_reason, 'reversal_of', v_orig.id)
    )
    RETURNING id INTO v_reversal_id;

    -- Compensating entries: debit and credit are swapped, accounts unchanged.
    INSERT INTO journal_entries (
        owner_id, transaction_id, ledger_account_id, currency,
        debit_minor, credit_minor, memo
    )
    SELECT owner_id, v_reversal_id, ledger_account_id, currency,
           credit_minor, debit_minor,
           'Reversal of transaction ' || v_orig.id
    FROM journal_entries
    WHERE owner_id = p_owner_id AND transaction_id = v_orig.id;

    PERFORM post_transaction(p_owner_id, v_reversal_id);

    UPDATE transactions
    SET status = 'reversed', reversed_by_transaction_id = v_reversal_id, updated_at = now()
    WHERE owner_id = p_owner_id AND id = v_orig.id;

    RETURN v_reversal_id;
END;
$$;

-- Transfer between the owner's own financial accounts: debits the
-- destination asset, credits the source asset. No income or expense is
-- created. Returns the posted transaction id.
CREATE OR REPLACE FUNCTION create_transfer(
    p_owner_id uuid,
    p_from_financial_account_id uuid,
    p_to_financial_account_id uuid,
    p_amount_minor bigint,
    p_occurred_at timestamptz DEFAULT now(),
    p_description text DEFAULT NULL,
    p_external_reference text DEFAULT NULL
)
RETURNS uuid
LANGUAGE plpgsql
AS $$
DECLARE
    v_from_ledger_id uuid;
    v_to_ledger_id uuid;
    v_currency char(3);
    v_tx_id uuid;
    v_active boolean;
BEGIN
    IF p_from_financial_account_id = p_to_financial_account_id THEN
        RAISE EXCEPTION 'Transfer source and destination must be different accounts';
    END IF;

    IF p_amount_minor IS NULL OR p_amount_minor <= 0 THEN
        RAISE EXCEPTION 'Transfer amount must be a positive integer of minor units';
    END IF;

    SELECT fa.ledger_account_id, fa.currency, fa.is_active
    INTO v_from_ledger_id, v_currency, v_active
    FROM financial_accounts fa
    WHERE fa.owner_id = p_owner_id AND fa.id = p_from_financial_account_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Source financial account not found for owner';
    END IF;
    IF NOT v_active THEN
        RAISE EXCEPTION 'Source financial account is inactive';
    END IF;

    SELECT fa.ledger_account_id, fa.is_active
    INTO v_to_ledger_id, v_active
    FROM financial_accounts fa
    JOIN ledger_accounts la
      ON la.owner_id = fa.owner_id AND la.id = fa.ledger_account_id
    WHERE fa.owner_id = p_owner_id
      AND fa.id = p_to_financial_account_id
      AND la.currency = v_currency;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Destination financial account not found for owner, or currency mismatch';
    END IF;
    IF NOT v_active THEN
        RAISE EXCEPTION 'Destination financial account is inactive';
    END IF;

    INSERT INTO transactions (
        owner_id, transaction_type, status, currency, amount_minor,
        description, occurred_at, external_reference, transfer_group_id
    ) VALUES (
        p_owner_id, 'transfer', 'draft', v_currency, p_amount_minor,
        COALESCE(p_description, 'Transfer between own accounts'),
        p_occurred_at, p_external_reference, gen_random_uuid()
    )
    RETURNING id INTO v_tx_id;

    INSERT INTO journal_entries (
        owner_id, transaction_id, ledger_account_id, currency,
        debit_minor, credit_minor
    ) VALUES
        (p_owner_id, v_tx_id, v_to_ledger_id, v_currency, p_amount_minor, 0),
        (p_owner_id, v_tx_id, v_from_ledger_id, v_currency, 0, p_amount_minor);

    PERFORM post_transaction(p_owner_id, v_tx_id);

    RETURN v_tx_id;
END;
$$;

-- ---------------------------------------------------------------------------
-- 8. Account creation and default chart of accounts
-- ---------------------------------------------------------------------------

-- Atomically create a user-facing financial account together with its
-- backing ledger asset account (1:1 mapping, same owner, same currency).
-- Returns the financial account id.
CREATE OR REPLACE FUNCTION create_financial_account(
    p_owner_id uuid,
    p_name text,
    p_provider text,
    p_account_type text,
    p_currency char(3) DEFAULT 'GHS',
    p_is_active boolean DEFAULT true,
    p_ingestion_enabled boolean DEFAULT false
)
RETURNS uuid
LANGUAGE plpgsql
AS $$
DECLARE
    v_profile_id uuid;
    v_next_code bigint;
    v_ledger_id uuid;
    v_financial_id uuid;
BEGIN
    SELECT id INTO v_profile_id FROM app_profiles WHERE id = p_owner_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Owner profile not found';
    END IF;

    IF p_name IS NULL OR length(btrim(p_name)) = 0 THEN
        RAISE EXCEPTION 'Financial account name must not be empty';
    END IF;

    -- Serialise code allocation per owner to avoid unique-violation races.
    PERFORM pg_advisory_xact_lock(hashtextextended('pfi_asset_codes:' || p_owner_id::text, 0));

    SELECT COALESCE(MAX(substring(code from '[0-9]+$')::bigint), 1000) + 10
    INTO v_next_code
    FROM ledger_accounts
    WHERE owner_id = p_owner_id AND account_type = 'asset' AND code ~ '^[0-9]+$';

    INSERT INTO ledger_accounts (
        owner_id, code, name, account_type, normal_balance, currency, is_system
    ) VALUES (
        p_owner_id, v_next_code::text, p_name, 'asset', 'debit', p_currency, true
    )
    RETURNING id INTO v_ledger_id;

    INSERT INTO financial_accounts (
        owner_id, ledger_account_id, name, provider, account_type,
        currency, is_active, ingestion_enabled
    ) VALUES (
        p_owner_id, v_ledger_id, btrim(p_name), p_provider, p_account_type,
        p_currency, p_is_active, p_ingestion_enabled
    )
    RETURNING id INTO v_financial_id;

    RETURN v_financial_id;
END;
$$;

-- Default system chart of accounts for a new owner. Idempotent.
CREATE OR REPLACE FUNCTION seed_default_chart_of_accounts(p_owner_id uuid)
RETURNS void
LANGUAGE sql
AS $$
    INSERT INTO ledger_accounts (owner_id, code, name, account_type, normal_balance, is_system)
    VALUES
        (p_owner_id, '3000', 'Opening Balances',        'equity',  'credit', true),
        (p_owner_id, '4000', 'Income',                  'income',  'credit', true),
        (p_owner_id, '4100', 'Allowance Income',        'income',  'credit', true),
        (p_owner_id, '4200', 'Refunds Received',        'income',  'credit', true),
        (p_owner_id, '5000', 'Food & Groceries',        'expense', 'debit',  true),
        (p_owner_id, '5100', 'Transport',               'expense', 'debit',  true),
        (p_owner_id, '5200', 'Utilities',               'expense', 'debit',  true),
        (p_owner_id, '5300', 'Education',               'expense', 'debit',  true),
        (p_owner_id, '5400', 'Health',                  'expense', 'debit',  true),
        (p_owner_id, '5500', 'Withdrawal Fees',        'expense', 'debit',  true),
        (p_owner_id, '5510', 'Transaction Fees',        'expense', 'debit',  true),
        (p_owner_id, '5990', 'Miscellaneous Expense',   'expense', 'debit',  true)
    ON CONFLICT (owner_id, code, currency) DO NOTHING;
$$;

-- Default accounting categories for a new owner. Idempotent.
CREATE OR REPLACE FUNCTION seed_default_categories(p_owner_id uuid)
RETURNS void
LANGUAGE sql
AS $$
    INSERT INTO transaction_categories (owner_id, name, category_type)
    VALUES
        (p_owner_id, 'Food',              'expense'),
        (p_owner_id, 'Transport',         'expense'),
        (p_owner_id, 'Utilities',         'expense'),
        (p_owner_id, 'Education',         'expense'),
        (p_owner_id, 'Health',            'expense'),
        (p_owner_id, 'Fees',              'fee'),
        (p_owner_id, 'Income',            'income'),
        (p_owner_id, 'Allowance',         'income'),
        (p_owner_id, 'Refund',            'income'),
        (p_owner_id, 'Internal Transfer', 'transfer'),
        (p_owner_id, 'Adjustment',        'adjustment'),
        (p_owner_id, 'Other',             'other')
    ON CONFLICT (owner_id, name) DO NOTHING;
$$;

-- Session-scoped owner context for RLS. Every application connection must
-- call this (or set_config('app.current_owner_id', <uuid>, false)) before
-- querying owner-scoped data. Unset context yields no rows (fail closed).
CREATE OR REPLACE FUNCTION set_owner_context(p_owner_id uuid)
RETURNS void
LANGUAGE sql
AS $$
    SELECT set_config('app.current_owner_id', p_owner_id::text, false);
$$;

-- ---------------------------------------------------------------------------
-- 9. Derived balances (the balance defect from the supplied package is fixed
--    here: unmatched LEFT JOIN rows, i.e. journal lines whose transaction is
--    not posted/reversed, are handled explicitly via t.id IS NULL BEFORE any
--    status comparison, so pending/draft amounts can never leak into
--    confirmed balances).
-- ---------------------------------------------------------------------------

CREATE VIEW financial_account_balances
WITH (security_invoker = true) AS
SELECT
    fa.owner_id,
    fa.id AS financial_account_id,
    fa.name,
    fa.provider,
    fa.account_type,
    fa.currency,
    fa.is_active,
    COALESCE(
        SUM(
            CASE
                WHEN t.id IS NULL THEN 0::bigint
                WHEN t.status NOT IN ('posted','reversed') THEN 0::bigint
                WHEN la.normal_balance = 'debit'
                    THEN je.debit_minor - je.credit_minor
                ELSE je.credit_minor - je.debit_minor
            END
        ), 0
    )::bigint AS balance_minor
FROM financial_accounts fa
JOIN ledger_accounts la
  ON la.owner_id = fa.owner_id AND la.id = fa.ledger_account_id
LEFT JOIN journal_entries je
  ON je.owner_id = fa.owner_id
 AND je.ledger_account_id = la.id
LEFT JOIN transactions t
  ON t.owner_id = je.owner_id
 AND t.id = je.transaction_id
 AND t.status IN ('posted','reversed')
WHERE fa.owner_id = NULLIF(current_setting('app.current_owner_id', true), '')::uuid
GROUP BY fa.owner_id, fa.id, fa.name, fa.provider, fa.account_type, fa.currency,
         fa.is_active, la.normal_balance;

COMMENT ON VIEW financial_account_balances IS
'Derived confirmed balances in minor units, from posted/reversed journal entries only. Requires app.current_owner_id session context.';

-- ---------------------------------------------------------------------------
-- 10. Acquisition tables (schema-only in Milestone 1; used from Milestone 2)
-- ---------------------------------------------------------------------------

CREATE TABLE transaction_sources (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    transaction_id uuid NOT NULL,
    source_type text NOT NULL CHECK (
        source_type IN ('sms','manual','import','api','adjustment','other')
    ),
    source_key text,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (owner_id, transaction_id)
        REFERENCES transactions(owner_id, id) ON DELETE RESTRICT
);

CREATE TABLE source_messages (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    provider text NOT NULL,
    candidate_account_id uuid,
    source_fingerprint text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    occurred_at timestamptz,
    protected_payload text,
    redacted_preview text,
    processing_status text NOT NULL DEFAULT 'received' CHECK (
        processing_status IN ('received','parsed','needs_review','posted','ignored','failed')
    ),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, id),
    UNIQUE (owner_id, provider, source_fingerprint),
    FOREIGN KEY (owner_id, candidate_account_id)
        REFERENCES financial_accounts(owner_id, id) ON DELETE RESTRICT
);

CREATE TABLE parser_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL,
    source_message_id uuid NOT NULL,
    parser_name text NOT NULL,
    parser_version text NOT NULL,
    result jsonb NOT NULL DEFAULT '{}'::jsonb,
    confidence numeric(5,4) CHECK (confidence >= 0 AND confidence <= 1),
    requires_review boolean NOT NULL DEFAULT true,
    run_status text NOT NULL CHECK (
        run_status IN ('success','partial','rejected','error')
    ),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (owner_id, source_message_id)
        REFERENCES source_messages(owner_id, id) ON DELETE RESTRICT
);

-- ---------------------------------------------------------------------------
-- 11. Purchase and behavioural enrichment tables (schema-only in Milestone 1)
-- ---------------------------------------------------------------------------

CREATE TABLE purchase_records (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    description text,
    purchased_at timestamptz,
    currency char(3) NOT NULL DEFAULT 'GHS',
    total_minor bigint CHECK (total_minor IS NULL OR total_minor >= 0),
    notes text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, id)
);

CREATE TABLE purchase_funding (
    owner_id uuid NOT NULL,
    purchase_id uuid NOT NULL,
    transaction_id uuid NOT NULL,
    allocated_minor bigint NOT NULL CHECK (allocated_minor > 0),
    PRIMARY KEY (owner_id, purchase_id, transaction_id),
    FOREIGN KEY (owner_id, purchase_id)
        REFERENCES purchase_records(owner_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (owner_id, transaction_id)
        REFERENCES transactions(owner_id, id) ON DELETE RESTRICT
);

CREATE TABLE purchase_items (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL,
    purchase_id uuid NOT NULL,
    name text NOT NULL,
    quantity numeric(12,3),
    unit text,
    amount_minor bigint CHECK (amount_minor IS NULL OR amount_minor >= 0),
    notes text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, id),
    FOREIGN KEY (owner_id, purchase_id)
        REFERENCES purchase_records(owner_id, id) ON DELETE RESTRICT
);

CREATE TABLE classification_labels (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    dimension text NOT NULL CHECK (
        dimension IN ('accounting','nutritional','behavioral_function')
    ),
    name text NOT NULL,
    description text,
    is_system boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, id),
    UNIQUE (owner_id, dimension, name)
);

CREATE TABLE item_classifications (
    owner_id uuid NOT NULL,
    purchase_item_id uuid NOT NULL,
    classification_label_id uuid NOT NULL,
    confidence numeric(5,4) CHECK (confidence >= 0 AND confidence <= 1),
    assigned_by text NOT NULL DEFAULT 'user' CHECK (
        assigned_by IN ('user','system','import')
    ),
    confirmed_by_user boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, purchase_item_id, classification_label_id),
    FOREIGN KEY (owner_id, purchase_item_id)
        REFERENCES purchase_items(owner_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (owner_id, classification_label_id)
        REFERENCES classification_labels(owner_id, id) ON DELETE RESTRICT
);

CREATE TABLE behavior_observations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    purchase_id uuid,
    purchase_item_id uuid,
    situation text,
    state text,
    planned_status text CHECK (planned_status IN ('yes','no','unknown')),
    expected_duration_days numeric(10,2) CHECK (
        expected_duration_days IS NULL OR expected_duration_days >= 0
    ),
    actual_duration_days numeric(10,2) CHECK (
        actual_duration_days IS NULL OR actual_duration_days >= 0
    ),
    utility_score smallint CHECK (utility_score BETWEEN 1 AND 5),
    solved_future_problem boolean,
    regret_score smallint CHECK (regret_score BETWEEN 1 AND 5),
    observed_at timestamptz NOT NULL DEFAULT now(),
    notes text,
    FOREIGN KEY (owner_id, purchase_id)
        REFERENCES purchase_records(owner_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (owner_id, purchase_item_id)
        REFERENCES purchase_items(owner_id, id) ON DELETE RESTRICT,
    CHECK (purchase_id IS NOT NULL OR purchase_item_id IS NOT NULL)
);

-- ---------------------------------------------------------------------------
-- 12. Intelligence and adaptation tables (schema-only in Milestone 1)
-- ---------------------------------------------------------------------------

CREATE TABLE analysis_periods (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    period_type text NOT NULL CHECK (period_type IN ('week','month','quarter','year','custom')),
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL,
    prompt_version_id uuid,
    status text NOT NULL DEFAULT 'planned' CHECK (
        status IN ('planned','running','completed','failed')
    ),
    data_coverage jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, id),
    CHECK (ends_at > starts_at)
);

CREATE TABLE behavior_profiles (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL UNIQUE REFERENCES app_profiles(id) ON DELETE RESTRICT,
    profile_data jsonb NOT NULL DEFAULT '{}'::jsonb,
    profile_version integer NOT NULL DEFAULT 1 CHECK (profile_version > 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    -- Composite unique required by profile_snapshots' same-owner FK below
    -- (the supplied package migration omitted it, which fails on apply).
    UNIQUE (owner_id, id)
);

CREATE TABLE profile_snapshots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    behavior_profile_id uuid NOT NULL,
    analysis_period_id uuid,
    profile_version integer NOT NULL,
    profile_data jsonb NOT NULL,
    evidence_summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (owner_id, behavior_profile_id)
        REFERENCES behavior_profiles(owner_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (owner_id, analysis_period_id)
        REFERENCES analysis_periods(owner_id, id) ON DELETE RESTRICT
);

CREATE TABLE prompt_versions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    version_number integer NOT NULL CHECK (version_number > 0),
    prompt_template text NOT NULL,
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    change_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, id),
    UNIQUE (owner_id, version_number)
);

ALTER TABLE analysis_periods
    ADD CONSTRAINT fk_analysis_prompt_version
    FOREIGN KEY (owner_id, prompt_version_id)
    REFERENCES prompt_versions(owner_id, id) ON DELETE RESTRICT;

CREATE TABLE prompt_configurations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    prompt_version_id uuid NOT NULL,
    is_active boolean NOT NULL DEFAULT false,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    activated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (owner_id, prompt_version_id)
        REFERENCES prompt_versions(owner_id, id) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX uq_active_prompt_configuration
    ON prompt_configurations(owner_id) WHERE is_active = true;

CREATE TABLE insights (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    analysis_period_id uuid,
    prompt_version_id uuid,
    insight_type text NOT NULL CHECK (
        insight_type IN ('observation','recommendation','prediction','reflection')
    ),
    insight_text text NOT NULL,
    target_metric text,
    expected_direction text CHECK (
        expected_direction IN ('increase','decrease','maintain','unknown')
    ),
    baseline_value numeric,
    confidence numeric(5,4) CHECK (confidence >= 0 AND confidence <= 1),
    supporting_evidence jsonb NOT NULL DEFAULT '[]'::jsonb,
    status text NOT NULL DEFAULT 'issued' CHECK (
        status IN (
            'issued','awaiting_evaluation','evaluated_positive',
            'evaluated_neutral','evaluated_negative','inconclusive','withdrawn'
        )
    ),
    issued_at timestamptz NOT NULL DEFAULT now(),
    -- Composite unique required by insight_evaluations / user_feedback
    -- same-owner FKs below (the supplied package migration omitted it).
    UNIQUE (owner_id, id),
    FOREIGN KEY (owner_id, analysis_period_id)
        REFERENCES analysis_periods(owner_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (owner_id, prompt_version_id)
        REFERENCES prompt_versions(owner_id, id) ON DELETE RESTRICT
);

CREATE TABLE insight_evaluations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    insight_id uuid NOT NULL,
    baseline_value numeric,
    observed_value numeric,
    outcome text NOT NULL CHECK (
        outcome IN ('positive','neutral','negative','inconclusive')
    ),
    evaluation_starts_at timestamptz,
    evaluation_ends_at timestamptz,
    confidence numeric(5,4) CHECK (confidence >= 0 AND confidence <= 1),
    context_notes text,
    metric_details jsonb NOT NULL DEFAULT '{}'::jsonb,
    evaluated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (owner_id, insight_id)
        REFERENCES insights(owner_id, id) ON DELETE RESTRICT,
    CHECK (
        evaluation_ends_at IS NULL
        OR evaluation_starts_at IS NULL
        OR evaluation_ends_at > evaluation_starts_at
    )
);

CREATE TABLE user_feedback (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES app_profiles(id) ON DELETE RESTRICT,
    insight_id uuid,
    feedback_type text NOT NULL CHECK (
        feedback_type IN ('useful','not_useful','acted_on','dismissed','comment')
    ),
    rating smallint CHECK (rating BETWEEN 1 AND 5),
    comment text,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (owner_id, insight_id)
        REFERENCES insights(owner_id, id) ON DELETE RESTRICT
);

-- ---------------------------------------------------------------------------
-- 13. Row level security: owner isolation enforced by the database
-- ---------------------------------------------------------------------------

-- Application sessions must set app.current_owner_id (session-scoped) via
-- set_owner_context(). Every owner-scoped table is readable/writable only
-- for rows whose owner matches the session context; unmatched context
-- returns no rows (fail closed). Database administration roles (migrations,
-- seeding) bypass RLS as the table owner/superuser by design.

ALTER TABLE app_profiles ENABLE ROW LEVEL SECURITY;
CREATE POLICY owner_isolation ON app_profiles
    USING (id = NULLIF(current_setting('app.current_owner_id', true), '')::uuid)
    WITH CHECK (id = NULLIF(current_setting('app.current_owner_id', true), '')::uuid);

DO $$
DECLARE
    t text;
    guc text := $e$NULLIF(current_setting('app.current_owner_id', true), '')::uuid$e$;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'ledger_accounts',
        'financial_accounts',
        'transaction_categories',
        'transactions',
        'journal_entries',
        'transaction_sources',
        'source_messages',
        'parser_runs',
        'purchase_records',
        'purchase_funding',
        'purchase_items',
        'classification_labels',
        'item_classifications',
        'behavior_observations',
        'analysis_periods',
        'behavior_profiles',
        'profile_snapshots',
        'prompt_versions',
        'prompt_configurations',
        'insights',
        'insight_evaluations',
        'user_feedback'
    ]
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY owner_isolation ON %I
             USING (owner_id = %s)
             WITH CHECK (owner_id = %s)',
            t, guc, guc
        );
    END LOOP;
END $$;

-- ---------------------------------------------------------------------------
-- 14. Application role
-- ---------------------------------------------------------------------------

-- pfi_app is the unprivileged role used by application connections; it is
-- subject to RLS. No password is provisioned here (local trust auth in dev /
-- test); production hosting must supply credentials via its own secret
-- management -- never in this repository.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'pfi_app') THEN
        CREATE ROLE pfi_app LOGIN;
    END IF;
END $$;

GRANT USAGE ON SCHEMA public TO pfi_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO pfi_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO pfi_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO pfi_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT EXECUTE ON FUNCTIONS TO pfi_app;

COMMIT;
