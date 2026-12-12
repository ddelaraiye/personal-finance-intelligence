# M3 Deliverable 2 — Architecture Proposal

## 1. Modelling stance

- **P1 — A purchase is an operational and analytical entity, not a financial fact.** The ledger records money movement; the purchase layer records what money was for. The two domains are not fused: no purchase columns on transactions, no transaction columns on purchases.
- **P2 — The funding allocation is the single unit of expenditure counting.** Purchase-attributed expenditure is always the sum of active allocation rows. Unallocated remainders, funding completeness and category attribution are derived by views. Double counting becomes a constraint problem, not a discipline problem.
- **P3 — The purchase layer reads the ledger and never writes it.** Creating, editing, classifying, observing, funding, voiding or cancelling a purchase produces zero journal entries. Every M1 invariant is preserved by construction.

## 2. Entity relationship model

```mermaid
erDiagram
    TRANSACTIONS ||--o{ JOURNAL_ENTRIES : "posts (M1, unchanged)"
    FINANCIAL_ACCOUNTS ||--|| LEDGER_ACCOUNTS : "1:1 asset backing (M1)"
    SOURCE_MESSAGES ||--o{ TRANSACTIONS : "M2 provenance"
    TRANSACTIONS ||--o{ PURCHASE_FUNDING : "allocates: expense, posted, not reversed"
    FINANCIAL_ACCOUNTS ||--o{ PURCHASE_FUNDING : "cash funding, account-only"
    PURCHASE_RECORDS ||--o{ PURCHASE_FUNDING : "funded by"
    SOURCE_MESSAGES ||--o| PURCHASE_RECORDS : "provenance, new FK"
    PURCHASE_RECORDS ||--o{ PURCHASE_ITEMS : "contains"
    PURCHASE_RECORDS ||--o{ PURCHASE_CLASSIFICATIONS : "purchase-level labels"
    PURCHASE_ITEMS ||--o{ ITEM_CLASSIFICATIONS : "item labels"
    CLASSIFICATION_LABELS ||--o{ PURCHASE_CLASSIFICATIONS : catalog
    CLASSIFICATION_LABELS ||--o{ ITEM_CLASSIFICATIONS : catalog
    PURCHASE_RECORDS ||--o{ BEHAVIOR_OBSERVATIONS : "optional context"
    PURCHASE_ITEMS ||--o{ BEHAVIOR_OBSERVATIONS : "optional item context"
```

Cardinality and enforcement highlights:

| Relationship | Cardinality | Enforcement |
|---|---|---|
| `purchase_funding → purchase_records` | 0..* per purchase | composite same-owner FK; purchase must be active |
| `purchase_funding → transactions` | 0..1 (exactly-one with cash path) | CHECK `num_nonnulls = 1`; trigger validates posted + expense + not reversed + currency + capacity |
| `purchase_funding → financial_accounts` | 0..1 (exactly-one with txn path) | composite same-owner FK; account active, currency match |
| `purchase_records → source_messages` | 0..1 | new composite same-owner FK (provenance) |
| classification tables → `classification_labels` | 1..* | composite same-owner FKs; `ON DELETE RESTRICT` keeps labels in use |
| `behavior_observations` target | exactly one | existing CHECK (purchase_id or purchase_item_id) |

The deliberate asymmetry: **transactions and financial accounts have no foreign keys pointing into the purchase layer.**

## 3. Proposed schema changes (migration 003 sketch — not implemented)

```sql
-- (a) Purchase lifecycle, provenance and vendor context
ALTER TABLE purchase_records
    ADD COLUMN status text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active','cancelled')),
    ADD COLUMN source_message_id uuid,
    ADD COLUMN vendor_name text;
ALTER TABLE purchase_records
    ADD CONSTRAINT fk_purchase_records_source_message
    FOREIGN KEY (owner_id, source_message_id)
    REFERENCES source_messages(owner_id, id) ON DELETE RESTRICT;

-- (b) Funding allocations: cash funding, voiding, single counting unit
ALTER TABLE purchase_funding DROP CONSTRAINT purchase_funding_pkey;
ALTER TABLE purchase_funding ADD COLUMN id uuid PRIMARY KEY DEFAULT gen_random_uuid();
ALTER TABLE purchase_funding ALTER COLUMN transaction_id DROP NOT NULL;
ALTER TABLE purchase_funding
    ADD COLUMN cash_account_id uuid,
    ADD COLUMN voided_at timestamptz,
    ADD COLUMN note text;
ALTER TABLE purchase_funding
    ADD CONSTRAINT fk_purchase_funding_cash_account
    FOREIGN KEY (owner_id, cash_account_id)
    REFERENCES financial_accounts(owner_id, id) ON DELETE RESTRICT;
ALTER TABLE purchase_funding
    ADD CONSTRAINT chk_funding_exactly_one_source
    CHECK (num_nonnulls(transaction_id, cash_account_id) = 1);
CREATE UNIQUE INDEX uq_purchase_funding_purchase_txn
    ON purchase_funding(owner_id, purchase_id, transaction_id)
    WHERE transaction_id IS NOT NULL AND voided_at IS NULL;

-- (c) Fee awareness (only proposed touch on an M1 table; additive, flagged for approval)
ALTER TABLE ledger_accounts ADD COLUMN is_fee_account boolean NOT NULL DEFAULT false;
UPDATE ledger_accounts SET is_fee_account = true
    WHERE is_system = true AND code IN ('5500','5510');
-- seed_default_chart_of_accounts extended to set the flag for new owners

-- (d) Purchase-level classification (non-itemised purchases)
CREATE TABLE purchase_classifications (
    owner_id uuid NOT NULL,
    purchase_id uuid NOT NULL,
    classification_label_id uuid NOT NULL,
    assigned_by text NOT NULL DEFAULT 'user'
        CHECK (assigned_by IN ('user','system','import')),
    confirmed_by_user boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, purchase_id, classification_label_id),
    FOREIGN KEY (owner_id, purchase_id)
        REFERENCES purchase_records(owner_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (owner_id, classification_label_id)
        REFERENCES classification_labels(owner_id, id) ON DELETE RESTRICT
);

-- (e) Idempotent label seeds per owner (mirrors seed_default_categories):
--   accounting: the 12 default chart-aligned categories
--   nutritional: carbohydrates, protein, vegetables, fat/oil, fibre, sugar, mixed meal, snack
--   behavioral_function: stabilizer, convenience, leak risk, buffer, performance, social
CREATE OR REPLACE FUNCTION seed_default_classification_labels(p_owner_id uuid) RETURNS void ...
```

The composite PK on `purchase_funding` must be replaced because a nullable `transaction_id` cannot carry uniqueness semantics in PostgreSQL; the surrogate `id` plus the partial unique index preserves the no-duplicate-allocation guarantee.

## 4. Funding integrity (triggers)

- **Allocation guard** (`BEFORE INSERT OR UPDATE ON purchase_funding`): purchase active; transaction path requires `status='posted'`, `transaction_type='expense'`, not reversed, currency = purchase currency, and capacity; cash path requires an active financial account with matching currency; allocation ≤ remaining funding basis.
- **Allocatable capacity** per transaction = `amount_minor` − journal debits on `is_fee_account` accounts − active allocations to other purchases. For principal 10,000 + fee 100 the capacity is exactly 10,000: **the fee can never be consumed by a purchase**.
- **Funding basis** per purchase = `COALESCE(total_minor, SUM(item amounts))`; a purchase with neither cannot be funded (loud error).
- **Reversal block** (`BEFORE UPDATE OF status ON transactions`): a transaction with active allocations cannot become `reversed` until they are voided (explicit, never silent).
- **Purchase-total guard**: `total_minor` cannot be reduced below the active funded amount.
- Indexes: `purchase_records(owner_id, purchased_at)`; `purchase_funding(purchase_id)`; partial `purchase_funding(owner_id, transaction_id) WHERE voided_at IS NULL AND transaction_id IS NOT NULL`.

## 5. Views (security_invoker, fail-closed owner predicate)

| View | Grain | Contract |
|---|---|---|
| `purchase_funding_status` | active purchase | funding basis, active allocated total, remaining, fully_funded; account-only allocations flagged unreconciled |
| `transaction_allocation_status` | posted transaction | amount, fee component, allocatable, active allocated, unallocated remainder; transfers/fees show allocatable = 0 (nothing silently lost) |
| `purchase_expenditure_attribution` | attributed amount | the attribution rule below |

## 6. The attribution rule (expenditure accounting)

For each active purchase:

1. If itemised: each item with an amount and an accounting label contributes that amount to the label; items without amount/label contribute to *uncategorised*. The residual (`total − Σ items`) is attributed to the purchase-level accounting label if present, else *uncategorised*.
2. If not itemised: the full total is attributed to the purchase-level accounting label, else *uncategorised*.

Because items + residual always partition the total, and purchases are funded only through allocations: **no amount is counted twice, and no funded amount disappears**. Transfers never appear (not allocatable); fees appear exactly once, from the ledger (AT-061), never inside a purchase.

## 7. Worked examples (pesewas)

| Scenario | Ledger event | Purchase layer | Guarantee |
|---|---|---|---|
| S1 one payment, one purchase | expense 10,000 | purchase 10,000; allocation 10,000 | 1:1; fully funded |
| S2 payment with fee | expense 10,100 = 10,000 + fee 100 (separate lines) | purchase 10,000; capacity exactly 10,000 | fee never fundable; counted once from ledger |
| S3 one payment, two purchases | expense 10,000 | purchases 6,000 + 4,000; two allocations | third allocation of any size rejected |
| S4 cash purchase, unreconciled | none yet | purchase 5,000; account-only allocation to Physical Cash | flagged until a manual cash expense is linked |
| S5 withdrawal with fee | cash_withdrawal 10,100 | no purchase possible | transfers/withdrawals are not expenditure |

## 8. Service boundaries (`app/purchases/`, no new dependencies)

| Module | Owns | Must not do |
|---|---|---|
| `service.py` (PurchaseService) | purchase CRUD/cancel; item CRUD; totals validation; provenance binding | post/reverse/transfer in the ledger |
| `funding.py` (FundingService) | allocate, void, re-allocate; link account-only allocation to a manual cash transaction | mutate transactions; implicit voids |
| `classify.py` | label catalog; purchase- and item-level assignments with `assigned_by`/`confirmed_by_user` | collapse dimensions; treat suggestions as confirmed |
| `observations.py` | optional behaviour capture | require any observation field for validity |

## 9. Data lifecycle

1. Financial event posted (M2 ingestion or manual service) — unchanged.
2. Purchase created, optionally with `source_message_id` provenance; when born from an ingested expense transaction the service pre-creates a full-amount allocation (user-editable, never silent).
3. Funding attached (transaction and/or cash); partial funding allowed and visible.
4. Enrichment (items, labels, observations) added over time; all optional; system suggestions stay distinct from user confirmations.
5. Cash reconciliation: optional manual cash expense linked via void + re-allocate; gap stays visible until closed.
6. Analysis consumes the views (M4/M5 read-only).
7. Correction/exit: metadata edits anytime; total cannot drop below funding; reversal requires voiding; cancel excludes from views; no hard delete with children.

## 10. Invariants preserved

| # | Invariant | Mechanism |
|---|---|---|
| I1 | posted ledger transactions immutable | purchase layer writes zero ledger rows |
| I2 | every posted transaction balanced | M1 deferred trigger untouched |
| I3 | transfers are not income/expenditure | allocation type whitelist (expense only) |
| I4 | fees separate expenses | `is_fee_account` excludes fee debits from capacity; fees counted once from ledger |
| I5 | integer pesewas | all M3 money columns bigint; quantities never multiplied into stored money |
| I6 | currency consistency | trigger requires equal currencies; GHS-only |
| I7 | ownership + RLS | standard owner policies; security_invoker views; composite same-owner FKs |
| I8 | no double counting | allocations are the counting unit; capacity enforced; attribution partitions exactly once |
