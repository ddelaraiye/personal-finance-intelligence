-- Personal Finance & Behavioural Intelligence System
-- Migration 003: Purchase and behavioural data layer enablements (Milestone 3)
--
-- Turns the Milestone 1 schema-only purchase/behaviour tables into the
-- working purchase substrate, mirroring how migration 002 enabled the
-- acquisition tables:
--   1. purchase lifecycle (draft -> completed | cancelled) with a
--      database-enforced state machine; cancelled purchases are frozen and
--      cannot carry funding allocations
--   2. purchase idempotency keys (source_key) so the cash-purchase flow is
--      safely retryable
--   3. funding-allocation bookkeeping: active vs released allocations
--      (released_at/released_reason) and allocation provenance (created_at)
--   4. funding integrity: eligible transaction types and capacity are
--      enforced BOTH eagerly (allocate_purchase_funding) and at COMMIT via
--      deferred constraint triggers, so even raw SQL cannot over-allocate a
--      transaction, fund a non-posted/non-expense transaction, over-fund a
--      known purchase total, or fund a cancelled purchase
--   5. reversals auto-release allocations (trigger on transactions), so a
--      reversed transaction can never keep counting towards expenditure
--   6. reconciliation views separating purchase-declared expenditure,
--      ledger-confirmed (allocated) expenditure and unreconciled differences
--   7. classification provenance: confirmed_at on item_classifications
--   8. seeded default classification labels for all three dimensions
--
-- The accounting ledger (M1) and the acquisition pipeline (M2) are NOT
-- modified: purchases reference transactions; nothing here rewrites
-- transactions, journal entries or posted-fact immutability.
--
-- Apply with scripts/apply_migrations.py. Rollback: 003_purchase_behavioural.down.sql.

BEGIN;

-- ---------------------------------------------------------------------------
-- 1. Purchase lifecycle and idempotency
-- ---------------------------------------------------------------------------

-- Minimum lifecycle: create (draft), update, complete, cancel.
-- draft      -> completed | cancelled | draft (edits allowed)
-- completed  -> cancelled | completed (corrections allowed; the purchase
--               happened, itemisation/funding enrichment may still change)
-- cancelled  -> terminal and frozen (a cancelled purchase never happened,
--               so it must never silently keep counting)
ALTER TABLE purchase_records
    ADD COLUMN status text NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'completed', 'cancelled')),
    ADD COLUMN source_key text;

CREATE UNIQUE INDEX uq_purchase_records_owner_source_key
    ON purchase_records(owner_id, source_key)
    WHERE source_key IS NOT NULL;

COMMENT ON COLUMN purchase_records.status IS
    'Lifecycle state: draft (being recorded), completed (confirmed purchase), cancelled (recorded in error; frozen).';
COMMENT ON COLUMN purchase_records.source_key IS
    'Client-supplied idempotency key making purchase recording safely retryable (same key can never produce a second purchase).';

CREATE OR REPLACE FUNCTION guard_purchase_lifecycle()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_active_allocations bigint;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        -- Cancelled purchases are frozen: no edits of any kind.
        IF OLD.status = 'cancelled' THEN
            RAISE EXCEPTION 'Cancelled purchases are immutable (purchase %)', OLD.id;
        END IF;

        -- Forward-only transitions.
        IF NEW.status NOT IN (OLD.status, 'completed', 'cancelled') THEN
            RAISE EXCEPTION 'Invalid purchase lifecycle transition % -> % (forward only)',
                OLD.status, NEW.status;
        END IF;

        -- Cancelling must not hide ledger-confirmed expenditure: allocations
        -- are released explicitly first.
        IF NEW.status = 'cancelled' AND OLD.status <> 'cancelled' THEN
            SELECT COUNT(*) INTO v_active_allocations
            FROM purchase_funding
            WHERE owner_id = NEW.owner_id
              AND purchase_id = NEW.id
              AND released_at IS NULL;
            IF v_active_allocations > 0 THEN
                RAISE EXCEPTION
                    'Purchase % has % active funding allocation(s); release them before cancelling',
                    NEW.id, v_active_allocations;
            END IF;
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_guard_purchase_lifecycle
BEFORE UPDATE ON purchase_records
FOR EACH ROW EXECUTE FUNCTION guard_purchase_lifecycle();

-- ---------------------------------------------------------------------------
-- 2. Funding-allocation bookkeeping
-- ---------------------------------------------------------------------------

-- An allocation is ACTIVE while released_at IS NULL. Released allocations
-- are retained as bookkeeping history (never deleted), so the audit trail of
-- funding changes survives.
ALTER TABLE purchase_funding
    ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
    ADD COLUMN released_at timestamptz,
    ADD COLUMN released_reason text,
    ADD COLUMN note text;

-- The Milestone 1 stub made (owner, purchase, transaction) the PRIMARY KEY,
-- which would forbid ever allocating the same transaction to the same
-- purchase again after a release — blocking legitimate corrections ("user
-- edits a purchase after its funding transaction has been posted"). Nothing
-- in M1/M2 uses this table (schema-only stub, no code references), so 003
-- replaces that constraint the same way 002 promoted the reference index:
-- at most one ACTIVE allocation per pair; released history rows are kept.
ALTER TABLE purchase_funding DROP CONSTRAINT purchase_funding_pkey;

CREATE UNIQUE INDEX uq_purchase_funding_active_pair
    ON purchase_funding(owner_id, purchase_id, transaction_id)
    WHERE released_at IS NULL;

CREATE INDEX idx_purchase_funding_tx_active
    ON purchase_funding(owner_id, transaction_id)
    WHERE released_at IS NULL;

COMMENT ON COLUMN purchase_funding.released_at IS
    'NULL while the allocation is active and counts towards expenditure; once set, the allocation is historical bookkeeping only.';
COMMENT ON COLUMN purchase_funding.released_reason IS
    'Why the allocation was released (e.g. transaction_reversed, manual correction).';

-- ---------------------------------------------------------------------------
-- 3. Controlled allocation function (eager validation + row locking)
-- ---------------------------------------------------------------------------

-- Allocate part of a posted expense transaction to a purchase.
-- Row-level locks on both the transaction and the purchase serialise
-- competing allocation operations, so concurrent allocations can never
-- over-allocate a transaction (each waiter re-reads capacity after the lock).
-- Only 'expense' transactions may fund purchases: transfers move money
-- between own accounts (not expenditure), reversals compensate earlier
-- postings, income/fees/adjustments are not purchase funding.
CREATE OR REPLACE FUNCTION allocate_purchase_funding(
    p_owner_id uuid,
    p_purchase_id uuid,
    p_transaction_id uuid,
    p_allocated_minor bigint
)
RETURNS bigint
LANGUAGE plpgsql
AS $$
DECLARE
    v_tx transactions%ROWTYPE;
    v_purchase purchase_records%ROWTYPE;
    v_tx_active bigint;
    v_purchase_active bigint;
BEGIN
    IF p_allocated_minor IS NULL OR p_allocated_minor <= 0 THEN
        RAISE EXCEPTION 'allocated_minor must be a positive integer of minor units';
    END IF;

    -- Lock the transaction row first: serialises competing allocators.
    SELECT * INTO v_tx
    FROM transactions
    WHERE owner_id = p_owner_id AND id = p_transaction_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Funding transaction not found for owner';
    END IF;
    IF v_tx.status <> 'posted' THEN
        RAISE EXCEPTION 'Only posted transactions can fund purchases (transaction % status: %)',
            p_transaction_id, v_tx.status;
    END IF;
    IF v_tx.transaction_type <> 'expense' THEN
        RAISE EXCEPTION 'Transaction type % cannot fund a purchase (only expense)',
            v_tx.transaction_type;
    END IF;

    SELECT * INTO v_purchase
    FROM purchase_records
    WHERE owner_id = p_owner_id AND id = p_purchase_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Purchase not found for owner';
    END IF;
    IF v_purchase.status = 'cancelled' THEN
        RAISE EXCEPTION 'Cannot fund a cancelled purchase (purchase %)', p_purchase_id;
    END IF;
    IF v_purchase.currency IS DISTINCT FROM v_tx.currency THEN
        RAISE EXCEPTION 'Purchase currency % does not match transaction currency %',
            v_purchase.currency, v_tx.currency;
    END IF;

    IF EXISTS (
        SELECT 1 FROM purchase_funding
        WHERE owner_id = p_owner_id
          AND purchase_id = p_purchase_id
          AND transaction_id = p_transaction_id
          AND released_at IS NULL
    ) THEN
        RAISE EXCEPTION 'Transaction % is already actively allocated to purchase %; release it first',
            p_transaction_id, p_purchase_id;
    END IF;

    SELECT COALESCE(SUM(allocated_minor), 0) INTO v_tx_active
    FROM purchase_funding
    WHERE owner_id = p_owner_id
      AND transaction_id = p_transaction_id
      AND released_at IS NULL;

    IF v_tx_active + p_allocated_minor > v_tx.amount_minor THEN
        RAISE EXCEPTION
            'Allocation exceeds transaction capacity: amount %, active allocations %, requested %',
            v_tx.amount_minor, v_tx_active, p_allocated_minor;
    END IF;

    IF v_purchase.total_minor IS NOT NULL THEN
        SELECT COALESCE(SUM(allocated_minor), 0) INTO v_purchase_active
        FROM purchase_funding
        WHERE owner_id = p_owner_id
          AND purchase_id = p_purchase_id
          AND released_at IS NULL;

        IF v_purchase_active + p_allocated_minor > v_purchase.total_minor THEN
            RAISE EXCEPTION
                'Allocation exceeds known purchase total: total %, active allocations %, requested %',
                v_purchase.total_minor, v_purchase_active, p_allocated_minor;
        END IF;
    END IF;

    INSERT INTO purchase_funding (owner_id, purchase_id, transaction_id, allocated_minor)
    VALUES (p_owner_id, p_purchase_id, p_transaction_id, p_allocated_minor);

    RETURN p_allocated_minor;
END;
$$;

-- Release an active allocation (explicit correction path). The allocation row
-- is kept as history; it simply stops counting.
CREATE OR REPLACE FUNCTION release_purchase_funding(
    p_owner_id uuid,
    p_purchase_id uuid,
    p_transaction_id uuid,
    p_reason text DEFAULT NULL
)
RETURNS void
LANGUAGE plpgsql
AS $$
DECLARE
    v_updated bigint;
BEGIN
    UPDATE purchase_funding
    SET released_at = now(),
        released_reason = COALESCE(p_reason, 'manual correction')
    WHERE owner_id = p_owner_id
      AND purchase_id = p_purchase_id
      AND transaction_id = p_transaction_id
      AND released_at IS NULL;

    GET DIAGNOSTICS v_updated = ROW_COUNT;
    IF v_updated = 0 THEN
        RAISE EXCEPTION 'No active allocation of transaction % to purchase % for owner',
            p_transaction_id, p_purchase_id;
    END IF;
END;
$$;

-- ---------------------------------------------------------------------------
-- 4. Database-level backstops (deferred constraint triggers)
-- ---------------------------------------------------------------------------
-- Same philosophy as the Milestone 1 balance trigger: the controlled function
-- gives good error messages, but even code that bypasses it cannot commit a
-- state that breaks funding integrity.

-- Every transaction with active allocations must be a posted expense and its
-- active allocations must fit inside its amount. Checked at COMMIT.
CREATE OR REPLACE FUNCTION enforce_transaction_allocation_capacity()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_owner uuid;
    v_tx_id uuid;
    v_tx transactions%ROWTYPE;
    v_active bigint;
BEGIN
    v_owner := COALESCE(NEW.owner_id, OLD.owner_id);
    v_tx_id := COALESCE(NEW.transaction_id, OLD.transaction_id);

    SELECT * INTO v_tx
    FROM transactions
    WHERE owner_id = v_owner AND id = v_tx_id;

    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    SELECT COALESCE(SUM(allocated_minor), 0) INTO v_active
    FROM purchase_funding
    WHERE owner_id = v_owner
      AND transaction_id = v_tx_id
      AND released_at IS NULL;

    IF v_active = 0 THEN
        RETURN NULL;  -- nothing active: nothing to protect
    END IF;

    IF v_tx.status <> 'posted' THEN
        RAISE EXCEPTION 'Transaction % has active purchase allocations but status %',
            v_tx_id, v_tx.status;
    END IF;
    IF v_tx.transaction_type <> 'expense' THEN
        RAISE EXCEPTION 'Transaction % has active purchase allocations but type % (only expense may fund purchases)',
            v_tx_id, v_tx.transaction_type;
    END IF;
    IF v_active > v_tx.amount_minor THEN
        RAISE EXCEPTION 'Transaction % is over-allocated: active allocations % exceed amount %',
            v_tx_id, v_active, v_tx.amount_minor;
    END IF;
    -- Currency consistency even when bypassing the controlled function.
    IF EXISTS (
        SELECT 1
        FROM purchase_funding pf
        JOIN purchase_records p
          ON p.owner_id = pf.owner_id AND p.id = pf.purchase_id
        WHERE pf.owner_id = v_owner
          AND pf.transaction_id = v_tx_id
          AND pf.released_at IS NULL
          AND p.currency IS DISTINCT FROM v_tx.currency
    ) THEN
        RAISE EXCEPTION 'Transaction % (currency %) has active allocations to purchases in another currency',
            v_tx_id, v_tx.currency;
    END IF;

    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER trg_enforce_transaction_allocation_capacity
AFTER INSERT OR UPDATE OR DELETE ON purchase_funding
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION enforce_transaction_allocation_capacity();

-- Purchases that carry allocations must stay fundable: a known total may not
-- drop below its active allocations, and a funded purchase may not be
-- cancelled by bypassing the lifecycle guard.
CREATE OR REPLACE FUNCTION enforce_purchase_allocation_bounds()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_active bigint;
BEGIN
    SELECT COALESCE(SUM(allocated_minor), 0) INTO v_active
    FROM purchase_funding
    WHERE owner_id = NEW.owner_id
      AND purchase_id = NEW.id
      AND released_at IS NULL;

    IF v_active = 0 THEN
        RETURN NULL;
    END IF;

    IF NEW.status = 'cancelled' THEN
        RAISE EXCEPTION 'Purchase % has active purchase allocations but is cancelled', NEW.id;
    END IF;

    IF NEW.total_minor IS NOT NULL AND v_active > NEW.total_minor THEN
        RAISE EXCEPTION 'Purchase % is over-funded: active allocations % exceed total %',
            NEW.id, v_active, NEW.total_minor;
    END IF;

    -- Currency consistency even when bypassing the controlled function.
    IF EXISTS (
        SELECT 1
        FROM purchase_funding pf
        JOIN transactions t
          ON t.owner_id = pf.owner_id AND t.id = pf.transaction_id
        WHERE pf.owner_id = NEW.owner_id
          AND pf.purchase_id = NEW.id
          AND pf.released_at IS NULL
          AND t.currency IS DISTINCT FROM NEW.currency
    ) THEN
        RAISE EXCEPTION 'Purchase % (currency %) has active allocations from transactions in another currency',
            NEW.id, NEW.currency;
    END IF;

    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER trg_enforce_purchase_allocation_bounds
AFTER UPDATE OF total_minor, status, currency ON purchase_records
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION enforce_purchase_allocation_bounds();

-- Itemised detail may be incomplete (total known, items missing) but it must
-- never contradict a known total: item amounts cannot exceed the total.
CREATE OR REPLACE FUNCTION enforce_purchase_item_total()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_owner uuid;
    v_purchase_id uuid;
    v_total bigint;
    v_items bigint;
BEGIN
    v_owner := COALESCE(NEW.owner_id, OLD.owner_id);
    v_purchase_id := COALESCE(NEW.purchase_id, OLD.purchase_id);

    SELECT total_minor INTO v_total
    FROM purchase_records
    WHERE owner_id = v_owner AND id = v_purchase_id;

    IF v_total IS NULL THEN
        RETURN NULL;
    END IF;

    SELECT COALESCE(SUM(amount_minor), 0) INTO v_items
    FROM purchase_items
    WHERE owner_id = v_owner AND purchase_id = v_purchase_id;

    IF v_items > v_total THEN
        RAISE EXCEPTION 'Purchase % item amounts (%) exceed its known total %',
            v_purchase_id, v_items, v_total;
    END IF;

    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER trg_enforce_purchase_item_total
AFTER INSERT OR UPDATE OR DELETE ON purchase_items
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION enforce_purchase_item_total();

-- ---------------------------------------------------------------------------
-- 5. Reversal interaction
-- ---------------------------------------------------------------------------
-- When a funded transaction is reversed (M1 reverse_transaction is untouched),
-- its allocations are automatically released in the same commit: reversed
-- money must never keep counting as purchase funding. The purchase record
-- itself is untouched (the purchase still happened; its ledger funding is now
-- unconfirmed, which the reconciliation views make visible).
CREATE OR REPLACE FUNCTION release_purchase_funding_on_reversal()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    UPDATE purchase_funding
    SET released_at = now(),
        released_reason = 'transaction_reversed'
    WHERE owner_id = NEW.owner_id
      AND transaction_id = NEW.id
      AND released_at IS NULL;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_release_purchase_funding_on_reversal
AFTER UPDATE OF status ON transactions
FOR EACH ROW
WHEN (NEW.status = 'reversed' AND OLD.status IS DISTINCT FROM 'reversed')
EXECUTE FUNCTION release_purchase_funding_on_reversal();

-- ---------------------------------------------------------------------------
-- 6. Purchase lifecycle functions
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION create_purchase(
    p_owner_id uuid,
    p_description text DEFAULT NULL,
    p_purchased_at timestamptz DEFAULT NULL,
    p_total_minor bigint DEFAULT NULL,
    p_currency char(3) DEFAULT 'GHS',
    p_notes text DEFAULT NULL,
    p_source_key text DEFAULT NULL
)
RETURNS uuid
LANGUAGE plpgsql
AS $$
DECLARE
    v_purchase_id uuid;
BEGIN
    IF p_total_minor IS NOT NULL AND p_total_minor < 0 THEN
        RAISE EXCEPTION 'purchase total_minor cannot be negative';
    END IF;

    INSERT INTO purchase_records (
        owner_id, description, purchased_at, currency, total_minor, notes, source_key
    ) VALUES (
        p_owner_id, p_description, p_purchased_at, p_currency, p_total_minor,
        p_notes, p_source_key
    )
    RETURNING id INTO v_purchase_id;

    RETURN v_purchase_id;
END;
$$;

-- NULL arguments mean "leave unchanged". Currency may only change while the
-- purchase carries no active allocations (allocation enforces currency match).
CREATE OR REPLACE FUNCTION update_purchase(
    p_owner_id uuid,
    p_purchase_id uuid,
    p_description text DEFAULT NULL,
    p_purchased_at timestamptz DEFAULT NULL,
    p_total_minor bigint DEFAULT NULL,
    p_notes text DEFAULT NULL,
    p_currency char(3) DEFAULT NULL
)
RETURNS void
LANGUAGE plpgsql
AS $$
DECLARE
    v purchase_records%ROWTYPE;
    v_active bigint;
BEGIN
    SELECT * INTO v
    FROM purchase_records
    WHERE owner_id = p_owner_id AND id = p_purchase_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Purchase not found for owner';
    END IF;
    IF v.status = 'cancelled' THEN
        RAISE EXCEPTION 'Cancelled purchases are immutable (purchase %)', p_purchase_id;
    END IF;
    IF p_total_minor IS NOT NULL AND p_total_minor < 0 THEN
        RAISE EXCEPTION 'purchase total_minor cannot be negative';
    END IF;

    IF p_currency IS NOT NULL AND p_currency IS DISTINCT FROM v.currency THEN
        SELECT COALESCE(SUM(allocated_minor), 0) INTO v_active
        FROM purchase_funding
        WHERE owner_id = p_owner_id
          AND purchase_id = p_purchase_id
          AND released_at IS NULL;
        IF v_active > 0 THEN
            RAISE EXCEPTION
                'Cannot change currency of purchase % while it has active funding allocations',
                p_purchase_id;
        END IF;
    END IF;

    UPDATE purchase_records
    SET description    = COALESCE(p_description, description),
        purchased_at   = COALESCE(p_purchased_at, purchased_at),
        total_minor    = COALESCE(p_total_minor, total_minor),
        notes          = COALESCE(p_notes, notes),
        currency       = COALESCE(p_currency, currency)
    WHERE owner_id = p_owner_id AND id = p_purchase_id;
END;
$$;

CREATE OR REPLACE FUNCTION complete_purchase(p_owner_id uuid, p_purchase_id uuid)
RETURNS void
LANGUAGE plpgsql
AS $$
BEGIN
    UPDATE purchase_records
    SET status = 'completed'
    WHERE owner_id = p_owner_id AND id = p_purchase_id
      AND status = 'draft';

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'Purchase % cannot be completed: not found for owner or not in draft state',
            p_purchase_id;
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION cancel_purchase(p_owner_id uuid, p_purchase_id uuid)
RETURNS void
LANGUAGE plpgsql
AS $$
BEGIN
    UPDATE purchase_records
    SET status = 'cancelled'
    WHERE owner_id = p_owner_id AND id = p_purchase_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Purchase % not found for owner', p_purchase_id;
    END IF;
    -- Active-allocation and terminal-state rejections come from the
    -- guard_purchase_lifecycle trigger.
END;
$$;

-- ---------------------------------------------------------------------------
-- 7. Reconciliation views
-- ---------------------------------------------------------------------------

-- Per-purchase funding state. Definitions:
--   total_minor              what the user declares the purchase cost
--                            (NULL = unknown / incomplete record)
--   item_detail_minor        sum of known item amounts (may be incomplete)
--   allocated_active_minor   active funding allocations (ledger evidence)
--   funding_state:
--     cancelled              purchase was cancelled (frozen)
--     unfunded               no active allocations
--     allocated_open_total   allocations exist but the total is unknown
--     partially_funded       known total, allocations cover only part
--     fully_funded           known total, allocations cover it
--   ledger_confirmed         at least one active allocation exists, i.e. the
--                            purchase is linked to posted ledger money
CREATE VIEW purchase_reconciliation
WITH (security_invoker = true) AS
SELECT
    p.owner_id,
    p.id AS purchase_id,
    p.description,
    p.status,
    p.purchased_at,
    p.currency,
    p.total_minor,
    COALESCE(items.item_detail_minor, 0)::bigint AS item_detail_minor,
    COALESCE(f.active_allocated_minor, 0)::bigint AS allocated_active_minor,
    CASE
        WHEN p.status = 'cancelled' THEN 'cancelled'
        WHEN COALESCE(f.active_allocated_minor, 0) = 0 THEN 'unfunded'
        WHEN p.total_minor IS NULL THEN 'allocated_open_total'
        WHEN COALESCE(f.active_allocated_minor, 0) >= p.total_minor THEN 'fully_funded'
        ELSE 'partially_funded'
    END AS funding_state,
    COALESCE(f.active_allocated_minor, 0) > 0 AS ledger_confirmed
FROM purchase_records p
LEFT JOIN (
    SELECT owner_id, purchase_id, SUM(allocated_minor) AS active_allocated_minor
    FROM purchase_funding
    WHERE released_at IS NULL
    GROUP BY owner_id, purchase_id
) f ON f.owner_id = p.owner_id AND f.purchase_id = p.id
LEFT JOIN (
    SELECT owner_id, purchase_id, SUM(amount_minor) AS item_detail_minor
    FROM purchase_items
    GROUP BY owner_id, purchase_id
) items ON items.owner_id = p.owner_id AND items.purchase_id = p.id;

COMMENT ON VIEW purchase_reconciliation IS
    'Per-purchase declared total vs item detail vs active (ledger-confirmed) funding, with a funding state. security_invoker: RLS applies.';

-- Expenditure reconciliation for the owner in session context. Definitions:
--   posted_expense_minor          ledger-confirmed expenditure: sum of posted
--                                 expense transactions (reversed postings are
--                                 excluded: their reversal transactions net
--                                 them out, and type=reversal rows are not
--                                 expenditure)
--   purchase_allocated_minor      portion of that expenditure attributed to
--                                 non-cancelled purchases via ACTIVE
--                                 allocations (never double counted: active
--                                 allocations per transaction are capped at
--                                 the transaction amount by constraint trigger)
--   unallocated_expense_minor     ledger-confirmed expenditure not yet
--                                 attributed to any purchase
--   purchase_declared_minor       sum of known purchase totals
--                                 (non-cancelled; NULL totals excluded)
--   unreconciled_difference_minor declared purchases minus allocated funding
--                                 (positive: purchases without confirmed
--                                 ledger funding; negative: funding allocated
--                                 to purchases whose totals are unknown)
CREATE VIEW expenditure_reconciliation
WITH (security_invoker = true) AS
WITH scope AS (
    SELECT NULLIF(current_setting('app.current_owner_id', true), '')::uuid AS owner_id
),
posted_expense AS (
    SELECT COALESCE(SUM(t.amount_minor), 0)::bigint AS total_minor
    FROM transactions t
    JOIN scope s ON s.owner_id = t.owner_id
    WHERE t.status = 'posted' AND t.transaction_type = 'expense'
),
allocated AS (
    SELECT COALESCE(SUM(pf.allocated_minor), 0)::bigint AS total_minor
    FROM purchase_funding pf
    JOIN scope s ON s.owner_id = pf.owner_id
    JOIN transactions t
      ON t.owner_id = pf.owner_id AND t.id = pf.transaction_id
    JOIN purchase_records p
      ON p.owner_id = pf.owner_id AND p.id = pf.purchase_id
    WHERE pf.released_at IS NULL
      AND t.status = 'posted'
      AND t.transaction_type = 'expense'
      AND p.status <> 'cancelled'
),
declared AS (
    SELECT COALESCE(SUM(p.total_minor), 0)::bigint AS total_minor
    FROM purchase_records p
    JOIN scope s ON s.owner_id = p.owner_id
    WHERE p.status <> 'cancelled' AND p.total_minor IS NOT NULL
)
SELECT
    s.owner_id,
    pe.total_minor AS posted_expense_minor,
    al.total_minor AS purchase_allocated_minor,
    pe.total_minor - al.total_minor AS unallocated_expense_minor,
    de.total_minor AS purchase_declared_minor,
    de.total_minor - al.total_minor AS unreconciled_difference_minor
FROM scope s
CROSS JOIN posted_expense pe
CROSS JOIN allocated al
CROSS JOIN declared de;

COMMENT ON VIEW expenditure_reconciliation IS
    'Owner-level expenditure reconciliation: ledger-confirmed vs purchase-declared vs allocated, with unreconciled differences. security_invoker: RLS applies; unset owner context yields zero totals (fail closed).';

-- ---------------------------------------------------------------------------
-- 8. Classification provenance and default labels
-- ---------------------------------------------------------------------------

ALTER TABLE item_classifications
    ADD COLUMN confirmed_at timestamptz;

COMMENT ON COLUMN item_classifications.assigned_by IS
    'Origin of the assignment: user (user-confirmed), system (suggestion), import (bulk load).';
COMMENT ON COLUMN item_classifications.confirmed_by_user IS
    'True only when the user has explicitly confirmed this classification (system suggestions stay unconfirmed until confirmed).';
COMMENT ON COLUMN item_classifications.confirmed_at IS
    'When the user confirmed the classification (NULL while unconfirmed).';

-- Default label sets for the three independent dimensions (BEHAVIORAL_
-- INTELLIGENCE section 3). Idempotent; namespaced per dimension.
CREATE OR REPLACE FUNCTION seed_default_classification_labels(p_owner_id uuid)
RETURNS void
LANGUAGE sql
AS $$
    INSERT INTO classification_labels (owner_id, dimension, name, is_system, description)
    VALUES
        (p_owner_id, 'accounting',          'Food',            true, 'Food and groceries'),
        (p_owner_id, 'accounting',          'Transport',       true, 'Transport costs'),
        (p_owner_id, 'accounting',          'Utilities',       true, 'Utilities'),
        (p_owner_id, 'accounting',          'Education',       true, 'Education'),
        (p_owner_id, 'accounting',          'Health',          true, 'Health'),
        (p_owner_id, 'accounting',          'Fees',            true, 'Fees and charges'),
        (p_owner_id, 'accounting',          'Other',           true, 'Other accounting category'),
        (p_owner_id, 'nutritional',         'Carbohydrates',   true, 'Carbohydrate-rich items'),
        (p_owner_id, 'nutritional',         'Protein',         true, 'Protein-rich items'),
        (p_owner_id, 'nutritional',         'Vegetables',      true, 'Vegetables'),
        (p_owner_id, 'nutritional',         'Fat/Oil',         true, 'Fats and oils'),
        (p_owner_id, 'nutritional',         'Fibre',           true, 'Fibre-rich items'),
        (p_owner_id, 'nutritional',         'Sugar',           true, 'Sugary items'),
        (p_owner_id, 'nutritional',         'Mixed Meal',      true, 'Mixed meals'),
        (p_owner_id, 'nutritional',         'Snack',           true, 'Snacks'),
        (p_owner_id, 'behavioral_function', 'Stabilizer',      true, 'Keeps the user''s system running'),
        (p_owner_id, 'behavioral_function', 'Convenience',     true, 'Bought for convenience'),
        (p_owner_id, 'behavioral_function', 'Leak Risk',       true, 'Candidate spending leak'),
        (p_owner_id, 'behavioral_function', 'Buffer',          true, 'Builds capacity or reserves'),
        (p_owner_id, 'behavioral_function', 'Performance',     true, 'Improves capability or output'),
        (p_owner_id, 'behavioral_function', 'Social',          true, 'Social or relational spending')
    ON CONFLICT (owner_id, dimension, name) DO NOTHING;
$$;

-- Assign one classification label to a purchase item (idempotent: assigning
-- an existing pair is a no-op). Provenance is recorded: assigned_by and
-- confidence come from the caller; confirming a system suggestion is a
-- separate explicit step (confirm_item_classification).
CREATE OR REPLACE FUNCTION assign_item_classification(
    p_owner_id uuid,
    p_purchase_item_id uuid,
    p_classification_label_id uuid,
    p_assigned_by text DEFAULT 'user',
    p_confidence numeric DEFAULT NULL
)
RETURNS boolean
LANGUAGE plpgsql
AS $$
DECLARE
    v_inserted bigint;
BEGIN
    IF p_assigned_by NOT IN ('user', 'system', 'import') THEN
        RAISE EXCEPTION 'assigned_by must be user, system or import';
    END IF;

    -- Same-owner FKs guarantee the pairing; RLS scopes visibility.
    -- A user assignment is confirmed at creation: confirmed_at is set then;
    -- system/import suggestions stay unconfirmed until the user confirms.
    INSERT INTO item_classifications (
        owner_id, purchase_item_id, classification_label_id,
        confidence, assigned_by, confirmed_by_user, confirmed_at
    )
    VALUES (
        p_owner_id, p_purchase_item_id, p_classification_label_id,
        p_confidence, p_assigned_by, p_assigned_by = 'user',
        CASE WHEN p_assigned_by = 'user' THEN now() END
    )
    ON CONFLICT (owner_id, purchase_item_id, classification_label_id) DO NOTHING;

    GET DIAGNOSTICS v_inserted = ROW_COUNT;
    RETURN v_inserted > 0;
END;
$$;

CREATE OR REPLACE FUNCTION confirm_item_classification(
    p_owner_id uuid,
    p_purchase_item_id uuid,
    p_classification_label_id uuid
)
RETURNS void
LANGUAGE plpgsql
AS $$
DECLARE
    v_updated bigint;
BEGIN
    UPDATE item_classifications
    SET confirmed_by_user = true,
        confirmed_at = now()
    WHERE owner_id = p_owner_id
      AND purchase_item_id = p_purchase_item_id
      AND classification_label_id = p_classification_label_id;

    GET DIAGNOSTICS v_updated = ROW_COUNT;
    IF v_updated = 0 THEN
        RAISE EXCEPTION 'Classification (item %, label %) not found for owner',
            p_purchase_item_id, p_classification_label_id;
    END IF;
END;
$$;

-- ---------------------------------------------------------------------------
-- 9. Grants for the application role
-- ---------------------------------------------------------------------------

GRANT SELECT ON purchase_reconciliation, expenditure_reconciliation TO pfi_app;
GRANT EXECUTE ON FUNCTION
    allocate_purchase_funding(uuid, uuid, uuid, bigint),
    release_purchase_funding(uuid, uuid, uuid, text),
    create_purchase(uuid, text, timestamptz, bigint, char(3), text, text),
    update_purchase(uuid, uuid, text, timestamptz, bigint, text, char(3)),
    complete_purchase(uuid, uuid),
    cancel_purchase(uuid, uuid),
    seed_default_classification_labels(uuid),
    assign_item_classification(uuid, uuid, uuid, text, numeric),
    confirm_item_classification(uuid, uuid, uuid)
TO pfi_app;

COMMIT;
