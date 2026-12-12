# Implementation Decisions — Milestone 1

Records the implementation decisions made while building the PostgreSQL
accounting foundation, especially deviations from the supplied engineering
handoff package (`docs/spec/migrations/001_initial_schema.sql`, preserved
verbatim for provenance). Each entry states what changed and why.

## D1 — Working migration derived from the supplied package

The supplied `001_initial_schema.sql` was adopted as the base: all table
definitions, check constraints, indexes and the immutability triggers are
kept as supplied. The working migration lives at `db/migrations/001_initial_schema.sql`;
the original is preserved untouched under `docs/spec/migrations/`. Deviations
are enumerated here so nothing is silently lost.

## D2 — Balance-view defect fixed (`t.id IS NULL`)

The supplied `financial_account_balances` view evaluates transaction status
before handling unmatched LEFT JOIN rows. For a journal line whose
transaction is not posted/reversed (draft, pending, needs_review, void),
the join misses, `t.status` is NULL, `NULL NOT IN ('posted','reversed')`
evaluates to NULL, the first WHEN branch does not match, and the CASE falls
through to the normal-balance branch — so **unposted amounts leak into
derived balances**.

The working view adds an explicit `WHEN t.id IS NULL THEN 0` branch ahead of
any status evaluation (plus a defensive status branch), and pins the fix
with test `test_at019_unposted_transactions_do_not_affect_balances`.

Additionally, the view is now:
- `WITH (security_invoker = true)` so RLS applies to the querying role
  (PostgreSQL 15+; tested on 18), and
- carries an explicit owner predicate on `app.current_owner_id` as
  defence in depth (unset context yields no rows).

## D3 — Database-level balance enforcement via deferred constraint trigger

Per `ACCOUNTING_RULES.md` §8, a row-level CHECK cannot enforce aggregate
balance. The supplied package relied on the `post_transaction` function
only. The working migration adds
`enforce_posted_transaction_balances()` as a **deferred constraint trigger**
(`DEFERRABLE INITIALLY DEFERRED`) on `transactions`: whenever a row is or
becomes `posted`/`reversed`, at COMMIT time it verifies

- at least two journal lines,
- a single journal currency equal to the header currency,
- total debits equal total credits,
- header `amount_minor` equals total journal debits.

This rejects unbalanced "posted" transactions **even when application code
bypasses the posting function and sets the status directly** (AT-014b/014c
demonstrate the rejection at commit). It complements, not replaces, the
controlled posting function.

## D4 — Header amount invariant

`transactions.amount_minor` must equal the total journal debits (gross
amount) of a posted/reversed transaction. Verified against every posting
pattern in the spec: plain expense (2,550), income (50,000), transfer
(10,000), withdrawal with fee (10,100 = 10,000 principal + 100 fee) and
reversals (mirror of the original). This makes the header a verifiable
summary rather than an unchecked duplicate; it is enforced both eagerly in
`post_transaction` (nice error messages) and at commit in D3's trigger
(authoritative).

## D5 — `post_transaction` refinements

- Returns `uuid` (the posted transaction id) instead of `void`, so callers
  and tests can chain operations.
- Additionally enforces: journal currency count == 1 **and** equal to the
  header currency; header amount == total debits (D4).
- Allowed source statuses remain `draft` and `needs_review`, as supplied.

## D6 — Two apply-time bugs in the supplied package fixed

The supplied migration **fails on a fresh database**: `profile_snapshots`
and `insight_evaluations`/`user_feedback` declare composite same-owner
foreign keys `REFERENCES behavior_profiles(owner_id, id)` /
`REFERENCES insights(owner_id, id)`, but neither target table declared the
required `UNIQUE (owner_id, id)`. PostgreSQL rejects such FKs with
`InvalidForeignKey` (`there is no unique constraint matching given keys`).
The working migration adds those composite uniques. (Discovered during the
first fresh-database apply; exactly the class of schema risk the handoff
asks to be reported.)

## D7 — `pgcrypto` made optional

The supplied migration requires `CREATE EXTENSION pgcrypto`, used only for
`gen_random_uuid()`. `gen_random_uuid()` is built in since PostgreSQL 13;
minimal/embedded distributions may not ship contrib modules. The extension
creation is wrapped in an exception-tolerant DO block so the migration
applies on any PostgreSQL 13+ installation.

## D8 — Ownership isolation and RLS design

- Row level security is **enabled** on every owner-scoped table (23 tables
  total, including the future-layer tables) with policy
  `owner_isolation`: `USING`/`WITH CHECK` on
  `owner_id = NULLIF(current_setting('app.current_owner_id', true), '')::uuid`
  (`app_profiles` uses `id` instead of `owner_id`).
- Application connections use the dedicated **`pfi_app`** role (LOGIN, no
  privileges beyond DML on public tables/functions). The role is created by
  the migration; no password is provisioned in the repository (local trust
  auth in dev/test). Production hosting/authentication remains an open
  decision in the package README; credentials must come from that system's
  secret management, never from this repository.
- Unset owner context yields no rows everywhere (fail closed), including
  the balance view (D2). Pinned by
  `test_at004_unset_owner_context_fails_closed`.
- Database administration roles (migrations, seeding, ad-hoc inspection)
  connect as the table owner/superuser and bypass RLS by design; the app
  path is the audited surface.
- PostgreSQL nuance handled in the Python layer: GUC changes made inside a
  transaction are reverted if that transaction aborts, so
  `LedgerEnv.commit()/rollback()` re-establish the owner context after
  every boundary (`app/ledger.py`).
- A convenience `set_owner_context(uuid)` SQL function wraps `set_config`
  with session scope for non-Python clients.

## D9 — New SQL functions (spec-mandated capabilities)

- `reverse_transaction(owner, tx, reason)`: creates a linked `reversal`
  transaction, inserts mirror-image journal entries (debit/credit swapped,
  same accounts), posts it, marks the original `reversed` with
  `reversed_by_transaction_id`, and preserves the original row and its
  journal entries untouched (AT-018). Re-reversal is rejected.
- `create_transfer(owner, from_fa, to_fa, amount, ...)`: atomically creates
  and posts a `transfer` transaction (debit destination asset, credit
  source asset; no income/expense), with `transfer_group_id` set (AT-012).
  Rejects self-transfers, non-positive amounts, currency mismatches and
  inactive accounts (D11).
- `create_financial_account(owner, name, provider, account_type, ...)`:
  creates the backing ledger **asset** account and the financial account
  atomically with matching currency (1:1 mapping per the data model;
  AT-005). Asset codes are allocated per owner (`1010`, `1020`, …) under an
  advisory lock to avoid allocation races.
- `seed_default_chart_of_accounts(owner)` / `seed_default_categories(owner)`:
  idempotent system chart (Opening Balances equity, Income/Allowance/Refund
  income, Food/Transport/Utilities/Education/Health/fees expense) and
  accounting categories for a new owner.

## D10 — Currency consistency guards

- A financial account's currency must equal its backing ledger account's
  currency (`guard_financial_account_currency` trigger).
- A ledger account's currency cannot change once journal entries or linked
  financial accounts exist (`guard_ledger_account_currency_change`), so
  recorded history cannot be silently re-denominated.

## D11 — Inactive accounts cannot receive transfers

`create_transfer` refuses source or destination accounts with
`is_active = false`. This protects the deferred Telecel account (AT-003)
from being posted to accidentally. Reversible decision: relaxing it later
is a one-line change plus a test update.

## D12 — Migration runner and rollback strategy

- `app/db.py` tracks applied migrations in `schema_migrations` (created by
  the runner, not by migration files) and executes each `NNN_*.sql` in
  filename order; `*.down.sql` files are skipped by the forward runner.
- `001_initial_schema.down.sql` drops all migration-created objects for a
  clean rollback (verified by a drop → re-apply round trip). The
  `schema_migrations` table is intentionally kept across rollbacks so the
  runner's history stays consistent.
- `scripts/apply_migrations.py` is the CLI entry point (`--ensure-db`
  creates the database if missing); re-running is a no-op.

## D13 — Test harness

- pytest + psycopg 3 against a **fresh throwaway database** per session
  (`PFI_TEST_DB`, default `pfi_test`): dropped, recreated, migrations
  applied by the session fixture — no reliance on pre-existing state.
- All application operations run through the `pfi_app` role with RLS owner
  context — the same path production code must use. AT-004 additionally
  opens a second owner connection to prove cross-owner isolation and fail-
  closed behaviour.
- Database-level integrity is exercised directly: AT-014b/014c bypass the
  posting function and demonstrate the deferred trigger rejecting an
  unbalanced posting at COMMIT; AT-017 exercises the immutability guards;
  AT-015/016 exercise row CHECK constraints.
- Each test operates on its own owner and is rolled back at teardown; data
  that must be visible to another connection is committed explicitly.

## D14 — Additive index for Milestone 2

`idx_transactions_owner_external_ref` (partial, on
`(owner_id, external_reference) WHERE external_reference IS NOT NULL`)
supports provider-reference duplicate detection in the acquisition
milestone without changing behaviour now.

## Known limitations (accepted for Milestone 1)

- Asset balances may go negative: the spec does not require an overdraft
  check, and enforcing one belongs to ingestion/workflow validation, not
  the ledger core. Revisit if a posting-time non-negative rule is wanted.
- Asset code allocation is serialised per owner via an advisory lock —
  correct for personal single-user use; revisit only for multi-writer
  scale.
- The deferred balance trigger checks rows touched in the current commit;
  previously posted rows are not re-checked on every commit (by design —
  their journal lines are immutable, D3/D2 guards cover mutations).
- `schema_migrations` is writable by `pfi_app` via default privileges;
  harmless (bookkeeping only) but noted for the record.

## Deviations deliberately NOT made

- No ORM, no framework, no background workers, no API layer: Milestone 1 is
  the database foundation plus a thin psycopg access layer, per the
  handoff's discretion rules ("do not add technologies merely because they
  are fashionable").
- No changes to the supplied table column sets or check constraints beyond
  D6/D10/D14 — future milestones (ingestion, behaviour, intelligence)
  consume this schema as-is.

## Milestone 2 — ingestion decisions (D15–D20)

### D15 — Wallet identity via explicit user mapping (`financial_accounts.external_key`)

INGESTION_SPEC section 1 requires account identity to be resolved from message
structure, sender metadata, destination identifiers "where safe, or explicit
user mapping; if ambiguous, queue for review". Migration 002 adds a nullable
`external_key` to `financial_accounts` with a per-owner unique partial index.
The service resolves `candidate_account_key` (the wallet identifier parsed
from message structure) against this mapping; anything unresolved — including
wallet-transfer destinations — enters the review queue, and approval can bind
the account explicitly (`approve(..., account_id=...)`). Resolution requires
`is_active`, which keeps the deferred Telecel account unreachable by
ingestion. Reversible: relaxed matching (e.g. alias tables) can be added later
without touching this contract.

### D16 — Two-layer duplicate detection

- **Layer 1 — content fingerprint** (Milestone 1 schema, used now): sha256 of
  `provider | sender | whitespace-normalised body`. Arrival time is excluded
  so re-delivery, replay or backfill of the same message deduplicates;
  distinct events differ in body content (reference/timestamp), which the
  fixture grammar guarantees. Enforced by
  `UNIQUE (owner_id, provider, source_fingerprint)` — the service inserts
  with `ON CONFLICT DO NOTHING` and reports a duplicate outcome.
- **Layer 2 — provider reference**: migration 002 promotes the Milestone 1
  lookup index to `UNIQUE (owner_id, external_reference)` on posted
  transactions. The same provider event arriving through a different capture
  path (reworded message, different fingerprint) cannot post twice. Reversals
  keep `external_reference` NULL (the Milestone 1 `reverse_transaction`
  creates them without one), so they never collide; posted facts, including
  the reference, are immutable by the Milestone 1 guard, which makes the
  reference a stable dedup key. A duplicate-reference message is recorded
  (`processing_status='parsed'`) but produces no second transaction.

### D17 — Review workflow on parser_runs + `ingestion_review_queue` view

`parser_runs` gains `review_status` ('pending'/'approved'/'rejected'),
`review_note`, `reviewed_at` and `resulting_transaction_id` (same-owner FK to
transactions). A run that requires review leaves its message
`needs_review` and surfaces in the `ingestion_review_queue` view
(`security_invoker = true`, RLS applies, unset owner context yields no rows).
- Unknown messages can only be rejected: approving would fabricate fields the
  parser never extracted (spec: "unknown or ambiguous values must not be
  silently fabricated").
- Rejection marks the message `ignored`; nothing ever posts from a rejected
  item.
- Approval re-validates and posts through the same code path as automatic
  posting, records `resulting_transaction_id`, and links provenance.

### D18 — Non-financial parsed events never post

`balance_notification` and `failed_transaction` parse successfully (parser
version and confidence are still recorded) but are routed away from the
ledger: the message is marked `ignored` and no transaction is created
(AT-033: a balance notification is not income; failed transactions move no
money). OTP-like and unrelated messages are dropped at the filter boundary
BEFORE persistence — no `source_messages` row is stored at all (AT-038, spec
section 7). The exclusion patterns are documented as synthetic; production
patterns require verified redacted samples (spec section 8).

### D19 — Manual cash service with idempotency keys

`record_manual_cash_transaction` supports expense / income / cash_deposit /
cash_withdrawal with an optional client-supplied idempotency key stored in
`transaction_sources.source_key` under
`UNIQUE (owner_id, source_type, source_key) WHERE source_key IS NOT NULL`
(migration 002). A retry with the same key returns the original transaction
(`duplicate=true`) instead of double-posting. Manual entries post
immediately (explicit user intent) and record provenance like ingested ones.
Withdrawal fees remain a separate journal component (D4/AT-034 semantics).

### D20 — Journal mapping defaults; no category on ingested postings

Ingested postings map events onto the system chart deterministically: income
→ 4000, payments/sends → 5990 (misc expense), fees → 5500, cash legs → the
resolved asset accounts; `wallet_transfer` reuses the Milestone 1
`create_transfer` and `reversal` reuses `reverse_transaction`. Header amount
equals total journal debits (D4). Ingested transactions intentionally carry
no accounting category — classification is behavioural/purchase-milestone
work, and reporting must expose the unclassified count (AT-063) rather than
pretend completeness.

### Discovery recorded: provenance cannot be merged after posting

The Milestone 1 immutability guard correctly blocks post-posting metadata
updates on posted transactions (`metadata` is an immutable fact). Ingestion
provenance therefore lives in `transaction_sources` (message → transaction),
`parser_runs.resulting_transaction_id` (run → transaction) and — for
transactions created through the ingestion path — the `metadata` object
passed at creation time.

## Milestone 3 — purchase and behavioural model decisions (D21–D30)

### D21 — Purchase lifecycle is a database-enforced state machine

`purchase_records.status` ('draft'/'completed'/'cancelled') with guard trigger
`guard_purchase_lifecycle`: transitions are forward-only (draft → completed |
cancelled, completed → cancelled), a cancelled purchase is frozen (no edits of
any kind), and cancelling requires releasing all active funding allocations
first (a cancelled purchase must never silently keep counting ledger-confirmed
expenditure). CRUD runs through controlled SQL functions (`create_purchase`,
`update_purchase`, `complete_purchase`, `cancel_purchase`) and the guard fires
even on raw SQL. Completed purchases stay editable: the purchase happened,
itemisation/funding is enrichment that may still be corrected.

### D22 — Funding is active-allocation bookkeeping; only posted expenses fund

- `purchase_funding` gains `released_at`/`released_reason`: an allocation is
  ACTIVE while `released_at IS NULL` and only active allocations count.
  Released rows are retained as history (never deleted), so the audit trail of
  funding changes survives.
- Eligible funding transactions = **posted `expense` transactions only**
  (checked eagerly in `allocate_purchase_funding` and re-checked at COMMIT by
  constraint trigger). Transfers move money between own accounts (not
  expenditure), reversals compensate earlier postings, income/fees/adjustments
  are not purchase funding. Tightest safe rule; widening it later is a
  one-line change plus test updates.
- Duplicate **active** (purchase, transaction) pairs are rejected ("release it
  first"). After a release the SAME pair may be re-allocated with a corrected
  amount (D31); funding may also continue with a different transaction.
- Purchase values, funding allocations and ledger values are kept conceptually
  distinct and are reconciled by views (D26), never collapsed into one number.

### D23 — Over-allocation prevention: row locks + deferred constraint triggers

`allocate_purchase_funding` locks both the transaction row and the purchase
row (`SELECT … FOR UPDATE`), serialising competing allocators: a waiter
re-reads capacity after the lock holder commits (READ COMMITTED gives each
statement a fresh snapshot). The authoritative guarantee is database-level,
mirroring the Milestone 1 D3 pattern — deferred constraint triggers reject at
COMMIT, even for raw SQL that bypasses the service:

- `trg_enforce_transaction_allocation_capacity`: a transaction with active
  allocations must be posted, of type 'expense', not over-allocated, and
  currency-consistent with the purchases it funds;
- `trg_enforce_purchase_allocation_bounds`: a funded purchase may not be
  cancelled, over-funded, or re-denominated;
- `trg_enforce_purchase_item_total`: item amounts may be incomplete but never
  exceed a known total.

Concurrency is pinned by a two-connection test: a racer that allocates after
full capacity is consumed is refused, and active allocations total exactly the
transaction amount (no double counting).

### D24 — Reversals auto-release allocations; M1 reverse_transaction untouched

When a transaction transitions to 'reversed', trigger
`trg_release_purchase_funding_on_reversal` releases its active allocations in
the same commit with reason 'transaction_reversed'. Reversed money therefore
never keeps counting as purchase funding. The purchase record itself is
untouched (the purchase still happened; its ledger funding becomes
unconfirmed, which the reconciliation views make visible). No Milestone 1
function was modified.

### D25 — Cash purchases reuse the Milestone 2 manual service

`record_cash_purchase` (app/purchases/cash.py) is ONE operation: it creates
the purchase, records the expense through the existing
`record_manual_cash_transaction` (no second expenditure system), allocates the
posted transaction's full header amount to the purchase, and completes it.
The purchase total equals the transaction header amount (goods + any fee —
the fee is part of what was paid, and remains a separate journal component).
Everything runs inside the caller's transaction: a mid-flow failure leaves no
orphan transaction and no unlinked purchase (pinned by a test). Idempotency
uses `purchase_records.source_key` (unique per owner, D29): a retry returns
the original purchase and reports duplicate=true. Historical or incomplete
purchases are recorded with `create_purchase` only (no confirmed ledger
funding) and stay distinguishable through reconciliation
(`funding_state='unfunded'`, `ledger_confirmed=false`).

### D26 — Three expenditure definitions and reconciliation views

- **Ledger-confirmed expenditure** (`posted_expense_minor`): sum of posted
  expense transactions. Reversed originals are excluded (their reversal
  transactions net them out) and type='reversal' rows are not expenditure.
- **Purchase-allocated expenditure** (`purchase_allocated_minor`): active
  allocations to non-cancelled purchases funded by posted expenses. Never
  double counted: active allocations per transaction are DB-capped at the
  transaction amount (D23).
- **Purchase-declared expenditure** (`purchase_declared_minor`): known
  purchase totals (NULL totals excluded — incomplete records are never
  presented as complete numbers).
- `unreconciled_difference_minor` = declared − allocated (positive: purchases
  without confirmed funding; negative: funding allocated to open-total
  purchases). `unallocated_expense_minor` = ledger-confirmed expenditure with
  no purchase attribution (kept visible, never silently assumed).
- Views `purchase_reconciliation` (per purchase, with `funding_state`:
  unfunded / allocated_open_total / partially_funded / fully_funded /
  cancelled, and `ledger_confirmed` boolean) and `expenditure_reconciliation`
  (owner totals) are `security_invoker` and fail closed without owner context.

### D27 — Classification: three dimensions, provenance, no versioning

The three dimensions stay independent label namespaces
(`classification_labels.dimension`: accounting / nutritional /
behavioral_function; UNIQUE (owner, dimension, name) — the same name may exist
in different dimensions). Item assignments are many-to-many with provenance:
`assigned_by` ('user'/'system'/'import'), `confirmed_by_user`, and new
`confirmed_at`. Assigning is idempotent (`assign_item_classification` returns
whether it inserted); user assignments are stored user-confirmed, system
suggestions stay unconfirmed until an explicit `confirm_item_classification`.
`seed_default_classification_labels` idempotently seeds the spec's default
label sets. No classification versioning in this milestone (deliberate —
avoids unnecessary elaboration; history remains reconstructible from rows).

### D28 — Behavioural metadata stays optional; durations live on observations

`behavior_observations` (Milestone 1 schema, now driven end to end) carries
situation/state/planned_status, expected and actual duration (independent —
AT-045), utility and regret scores (1–5, database CHECKs — AT-046). A purchase
can be accounted for with zero observations (AT-042). Durations are NOT
duplicated onto purchase_items: item-level observations reference the item,
purchase-level ones the purchase. Itemisation may be partial (items without
amounts, totals without items) but never contradictory (D23 trigger).

### D29 — Purchase idempotency keys

`purchase_records.source_key` with `UNIQUE (owner_id, source_key) WHERE
source_key IS NOT NULL` mirrors the Milestone 2 manual-entry idempotency
(D19): recording purchases — including the whole cash-purchase flow — is
safely retryable.

### D30 — Deliberately NOT done in Milestone 3

No AI/insight generation, no adaptive prompts, no forecasting, no weekly
reports or Financial Wrapped, no production SMS ingestion, no frontend, and
no reporting beyond the reconciliation views (AT-063/AT-064 reporting
coverage belongs to the reporting milestone). Transactions still carry no
accounting category (D20 unchanged); classification is item-level. No
purchase↔transaction metadata rewriting: posted financial facts remain
immutable; purchases reference them.

## Milestone 3 — late implementation corrections (D31–D32)

### D31 — `purchase_funding` stub primary key replaced by an active-pair unique index

The Milestone 1 stub table made `(owner_id, purchase_id, transaction_id)` the
PRIMARY KEY, which would forbid ever allocating the same transaction to the
same purchase again after a release — freezing the "user edits a purchase
after its funding transaction has been posted" correction path the M3
authorisation explicitly required. Nothing in M1/M2 uses the table (schema-only
stub, zero code references), so migration 003 replaces the constraint the same
way migration 002 promoted the provider-reference index:

- `uq_purchase_funding_active_pair` — `UNIQUE (owner_id, purchase_id,
  transaction_id) WHERE released_at IS NULL`: at most one ACTIVE allocation
  per pair (race-safe: allocators are serialised by row locks, D23);
- `idx_purchase_funding_tx_active` — capacity lookups per transaction;
- released rows are retained as append-only history;
- the `.down.sql` restores the stub primary key exactly (round-trip verified).

Pinned by `test_release_then_reallocate_same_pair_with_corrected_amount`.

### D32 — User assignments are confirmed at creation (`confirmed_at`)

`assign_item_classification` originally set `confirmed_by_user = true` for
`assigned_by = 'user'` but left `confirmed_at` NULL (only
`confirm_item_classification` set it), producing contradictory provenance
(user-confirmed with no confirmation time). Migration 003 now sets
`confirmed_at = now()` when the assignment is a user confirmation; system and
import suggestions keep `confirmed_at IS NULL` until the user explicitly
confirms them. Pinned in `test_provenance_user_assignment_is_confirmed_immediately`.
