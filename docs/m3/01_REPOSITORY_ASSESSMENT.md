# M3 Deliverable 1 — Repository Assessment

Baseline verified: remote `main` @ `75095b7` (PR #4 merge, 2026-12-12). All statements below were re-verified against the GitHub remote and a clean fresh clone; nothing rests on memory of earlier milestones.

## 1. Milestone 1: accounting foundation (closed)

Migration `001_initial_schema.sql` plus a thin psycopg access layer:

- **Ledger core**: `transactions` (type, status lifecycle draft → pending → needs_review → posted → reversed → void, header `amount_minor` in integer pesewas, immutable posted facts) and `journal_entries` posting to per-owner chart-of-accounts rows.
- **Controlled posting**: `post_transaction()` validates balance, single currency, header consistency; a **database-level deferred constraint trigger** rejects unbalanced posted transactions even when application code bypasses the function (AT-014 evidence).
- **Reversals and transfers**: `reverse_transaction()` creates compensating entries and never mutates the original; `create_transfer()` moves money between own accounts with no income/expense; fees are separate expense postings.
- **Derived balances**: `financial_account_balances` view (security_invoker, owner-predicated) with the `t.id IS NULL` defect from the supplied package fixed and pinned by AT-019.
- **Ownership**: RLS on every owner-scoped table via `owner_isolation` policies; `pfi_app` role + `app.current_owner_id` session context; unset context fails closed.
- Tests AT-001..AT-020 (23 tests) passing; verification log preserved in-repo.

Two M1 properties matter more than any table for M3:

1. **Invariants live in the database** (DECISIONS D3, D4, D10) — the application is never the only enforcement layer.
2. **Provenance cannot be merged after posting** — the immutability guard blocks post-posting metadata updates (recorded during M2). Any design attaching purchase context to posted transactions collides with this guard; therefore the purchase layer must reference transactions, never the reverse.

## 2. Milestone 2: acquisition pipeline (closed)

Migration `002_acquisition_pipeline.sql` + `app/ingestion/` package, tests AT-030..AT-038, combined suite **41 passed / 0 failed** on a fresh clone (PostgreSQL 18.6):

- OS-neutral source adapter contract (`adapters.py`) + fixture adapter.
- Two-layer duplicate detection: content fingerprint uniqueness on `source_messages`; UNIQUE `(owner_id, external_reference)` on posted transactions.
- Synthetic MTN parser `mtn_sms_v0` with versioned parser runs; fee components carried separately from principal in parser output and journal mapping (AT-034).
- Wallet identity resolution via explicit `financial_accounts.external_key` mapping; unresolved identity → review queue (`ingestion_review_queue` view + approve/reject services).
- Idempotent manual cash service (`manual.py`) with `source_key` retries.
- **D20**: ingested postings intentionally carry no accounting category; classification belongs to the purchase milestone; reporting must expose the unclassified count.

## 3. What already exists for M3 (schema-only purchase layer)

Migration 001 section 11 creates, but no code uses:

| Table | Key facts |
|---|---|
| `purchase_records` | nullable `total_minor` (incomplete purchases already representable), nullable `purchased_at`, description, notes |
| `purchase_funding` | composite PK (owner, purchase, transaction); `transaction_id NOT NULL`; `allocated_minor > 0` |
| `purchase_items` | name, `quantity numeric(12,3)`, unit, nullable `amount_minor`, notes |
| `classification_labels` | user-owned catalog; dimension CHECK (`accounting`, `nutritional`, `behavioral_function`); UNIQUE (owner, dimension, name); `is_system` |
| `item_classifications` | many-to-many item↔label; `confidence`, `assigned_by` (user/system/import), `confirmed_by_user` |
| `behavior_observations` | one flexible row per purchase XOR item: situation, state, planned_status, expected/actual duration, utility 1–5, regret 1–5, solved_future_problem |

All six are RLS-enabled with the standard policy. The package's acceptance tests AT-040..AT-046 already target exactly these tables.

## 4. Gap analysis (what the skeleton cannot yet express)

| # | Gap | Why it blocks M3 | Closed by |
|---|---|---|---|
| G1 | `purchase_funding` requires a transaction (NOT NULL, part of composite PK) | Cash purchase without an ingested transaction cannot be recorded | D-M3-01/03: surrogate PK, nullable `transaction_id`, `cash_account_id` alternative |
| G2 | No funding validation | Over-allocation, duplicate allocations, transfer/fee funding possible | D-M3-04: trigger-enforced invariants |
| G3 | No purchase lifecycle, provenance, vendor | Cannot cancel, trace to source message, or record vendor | D-M3-11: `status`, `source_message_id`, `vendor_name` (additive) |
| G4 | Classification attaches to items only | Non-itemised purchase has nowhere to carry its accounting category | D-M3-12: `purchase_classifications` |
| G5 | No fee-component awareness | GHS 100 payment + GHS 1 fee appears allocatable up to GHS 101 | D-M3-05: `is_fee_account` flag; allocatable = amount − fees |
| G6 | No reconciliation/attribution views | Funding status, unallocated amounts, category expenditure not queryable safely | Views in Deliverable 2 §5 |
| G7 | No reversal propagation policy | Reversing a funded transaction would leave allocations counting reversed money | D-M3-10: reversal blocked until voided |
| G8 | Label catalog ships empty | First use needs manual catalog setup | D-M3-07: `seed_default_classification_labels(owner)` |

## 5. Reuse inventory (consumed unchanged)

| Component | Location | Role in M3 |
|---|---|---|
| `LedgerEnv` + owner context | `app/ledger.py` | Every purchase-layer operation runs on the same RLS-scoped environment |
| Posting / reversal / transfer functions | migration 001 (SQL) | Untouched; purchase layer only reads posted transactions |
| `financial_account_balances` view | migration 001 | Balances stay derived; purchase activity cannot alter them |
| Manual cash service | `app/ingestion/manual.py` | Records the optional cash-outflow event a cash purchase reconciles to |
| Provenance rows | `transaction_sources`, `parser_runs` | Source of the purchase `source_message_id` provenance link |
| Migration runner + test harness | `app/db.py`, `tests/conftest.py`, `scripts/run_tests.sh` | Migration 003 and the M3 suite plug into the existing fresh-database protocol |
| RLS policy pattern + `pfi_app` | migration 001 §13–14 | New tables/views adopt the identical pattern; default privileges already cover new tables |

**Constraint check**: M3's schema work is additive or touches only unused tables. The single exception proposed is the additive `is_fee_account` boolean on `ledger_accounts` (D-M3-05), flagged for approval. No working implementation is rewritten.
