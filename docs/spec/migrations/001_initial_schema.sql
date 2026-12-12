-- Personal Finance & Behavioural Intelligence System
-- Migration 001: PostgreSQL accounting foundation
-- Amounts are integer minor units (pesewas for GHS).
-- Apply to a fresh PostgreSQL database. Review with the engineering agent before production.
--
-- NOTE (2026-12-12): This file is preserved VERBATIM from the engineering handoff
-- package v0.1 for provenance. The working migration lives at db/migrations/ and
-- documents its deviations from this file in docs/DECISIONS.md.

BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE app_profiles (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name text,
    base_currency char(3) NOT NULL DEFAULT 'GHS',
    timezone text NOT NULL DEFAULT 'Africa/Accra',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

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
    updated_at timestamptz NOT NULL DEFAULT now()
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

-- Controlled posting function. It posts only balanced transactions.
CREATE OR REPLACE FUNCTION post_transaction(p_owner_id uuid, p_transaction_id uuid)
RETURNS void
LANGUAGE plpgsql
AS $$
DECLARE
    v_status text;
    v_debits bigint;
    v_credits bigint;
    v_line_count integer;
    v_currency_count integer;
BEGIN
    SELECT status INTO v_status
    FROM transactions
    WHERE owner_id = p_owner_id AND id = p_transaction_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Transaction not found for owner';
    END IF;

    IF v_status <> 'draft' AND v_status <> 'needs_review' THEN
        RAISE EXCEPTION 'Only draft or reviewed transactions can be posted';
    END IF;

    SELECT
        COALESCE(SUM(debit_minor), 0),
        COALESCE(SUM(credit_minor), 0),
        COUNT(*),
        COUNT(DISTINCT currency)
    INTO v_debits, v_credits, v_line_count, v_currency_count
    FROM journal_entries
    WHERE owner_id = p_owner_id AND transaction_id = p_transaction_id;

    IF v_line_count < 2 THEN
        RAISE EXCEPTION 'A posted transaction requires at least two journal entries';
    END IF;

    IF v_currency_count <> 1 THEN
        RAISE EXCEPTION 'All journal entries must use the same currency';
    END IF;

    IF v_debits <= 0 OR v_debits <> v_credits THEN
        RAISE EXCEPTION 'Journal entries are not balanced';
    END IF;

    UPDATE transactions
    SET status = 'posted', updated_at = now()
    WHERE owner_id = p_owner_id AND id = p_transaction_id;
END;
$$;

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

-- Derived balance in minor units, respecting normal balance.
CREATE VIEW financial_account_balances AS
SELECT
    fa.owner_id,
    fa.id AS financial_account_id,
    fa.name,
    fa.provider,
    fa.currency,
    COALESCE(
        SUM(
            CASE
                WHEN t.status NOT IN ('posted','reversed') THEN 0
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
GROUP BY fa.owner_id, fa.id, fa.name, fa.provider, fa.currency, la.normal_balance;

COMMIT;
