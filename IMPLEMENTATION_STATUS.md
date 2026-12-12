# Implementation Status

Execution record for the Personal Finance Intelligence System. Updated as work progresses.

Last updated: 2026-12-12

## Product milestones

| Milestone | Scope | Status |
|---|---|---|
| 0 | Repository and environment reconnaissance | Done |
| 1 | PostgreSQL accounting foundation (schema, posting, transfers, reversals, balances, RLS) | **Done — PR #1 (feature/milestone-1-postgres-foundation → main)** |
| 2 | Acquisition foundation (source adapters, parser runs, review queue) | Not started |
| 3 | Purchase and behavioural model | Not started |
| 4 | Intelligence foundation | Not started |
| 5 | Reporting and application experience | Not started |

## Milestone 1 — execution record

### Environment inspected

- GitHub repository `ddelaraiye/personal-finance-intelligence` (public, default branch `main`); the engineering handoff package v0.1 supplied with the assignment was imported verbatim under `docs/spec/` (commits `7f4b6d0`, `07d34e3` on `main`), including the supplied starting migration preserved untouched at `docs/spec/migrations/001_initial_schema.sql` for provenance.
- Test runtime: Python 3.12, pytest 9, psycopg 3 (binary); PostgreSQL **18.6** server (embedded distribution) on localhost — no system install available in the build environment, so `scripts/start_dev_db.py` boots a self-contained server (works identically against any PostgreSQL 15+).

### Existing code reused

- The supplied package migration was adopted as the base for the working migration rather than rewritten (deviations documented, see below).
- No other pre-existing project code existed in the repository (fresh repo).

### Files created/modified (feature branch)

| File | Purpose |
|---|---|
| `db/migrations/001_initial_schema.sql` | Full accounting schema + controlled posting/reversal/transfer functions + balance view (defect fixed) + RLS + `pfi_app` role |
| `db/migrations/001_initial_schema.down.sql` | Rollback script (drop → re-apply round trip verified) |
| `app/db.py` | Migration runner with `schema_migrations` bookkeeping; forward apply + rollback |
| `app/ledger.py` | Thin ledger access layer: owner context (RLS), accounts, transactions, posting, reversal, transfer, balances |
| `tests/conftest.py` | Fresh throwaway database per session; `pfi_app` role; fresh owner per test |
| `tests/test_accounts_ownership.py` | AT-001..AT-005 + seed idempotency |
| `tests/test_ledger.py` | AT-010..AT-020 |
| `scripts/apply_migrations.py` | CLI migration runner (`--ensure-db`) |
| `scripts/seed_initial_accounts.py` | Dev owner + MTN MoMo Wallet 1/2 + Physical Cash (+ optional inactive Telecel) |
| `scripts/start_dev_db.py` | Embedded PostgreSQL server bootstrap |
| `scripts/run_tests.sh` | Acceptance suite runner against a fresh test database |
| `docs/DECISIONS.md` | D1–D14: every deviation from the supplied package, with rationale |

### Database migration result

- `001_initial_schema.sql` applied cleanly to a **fresh database** (log excerpt):
  ```
  $ python scripts/apply_migrations.py --dsn .../pfi_dev --ensure-db
  Applied 1 migration(s):
    - 001_initial_schema.sql
  $ python scripts/apply_migrations.py --dsn .../pfi_dev
  No pending migrations.
  ```
- Rollback verified: `rollback_migrations()` → all tables/views/functions dropped (only `schema_migrations` bookkeeping remains) → re-apply restores the schema.
- Seeding verified:
  ```
  $ python scripts/seed_initial_accounts.py --dsn .../pfi_dev
  Owner 'Primary Owner' created: 7bf5614f-ec65-42bc-ac86-7420f5571cff
  Accounts:
    - MTN MoMo Wallet 1      MTN      balance=0 pesewas
    - MTN MoMo Wallet 2      MTN      balance=0 pesewas
    - Physical Cash          CASH     balance=0 pesewas
  $ python scripts/seed_initial_accounts.py --dsn ... --with-telecel --owner-name 'Second Owner (Telecel)'
    - Telecel Cash           TELECEL  balance=0 pesewas  [inactive]
  ```

### Tests executed (commands and results)

Command: `python -m pytest -v` (env: `PFI_TEST_DSN=postgresql://postgres@localhost:5432/postgres`, `PFI_TEST_DB=pfi_test`) — the session fixture **drops and recreates the throwaway database, then applies migrations** before any test runs.

Result: **23 passed, 0 failed, 0 skipped** (~0.5s).

| Acceptance test | Test | Result |
|---|---|---|
| AT-001 | `test_at001_two_mtn_wallets_remain_distinct` | PASSED |
| AT-002 | `test_at002_physical_cash_account` | PASSED |
| AT-003 | `test_at003_telecel_exists_inactive_without_ingestion` | PASSED |
| AT-004 | `test_at004_owner_cannot_read_or_write_another_owners_data` + `test_at004_unset_owner_context_fails_closed` | PASSED ×2 |
| AT-005 | `test_at005_financial_account_maps_to_same_owner_asset_ledger` | PASSED |
| AT-010 | `test_at010_expense_2550_minor_units` (+ `test_at010b_transaction_with_category`) | PASSED ×2 |
| AT-011 | `test_at011_receive_500_credits_income` | PASSED |
| AT-012 | `test_at012_internal_transfer_is_not_income_or_expense` (+ `test_at012b_transfer_rejects_bad_inputs`) | PASSED ×2 |
| AT-013 | `test_at013_withdrawal_with_separate_fee` | PASSED |
| AT-014 | `test_at014a` (function rejects), `test_at014b` (deferred trigger rejects direct status flip at COMMIT), `test_at014c` (posted with <2 lines rejected) | PASSED ×3 |
| AT-015 | `test_at015_both_debit_and_credit_rejected` | PASSED |
| AT-016 | `test_at016_neither_debit_nor_credit_rejected` | PASSED |
| AT-017 | `test_at017_posted_journal_entries_cannot_be_edited_or_deleted` | PASSED |
| AT-018 | `test_at018_reversal_preserves_original_and_restores_balance` | PASSED |
| AT-019 | `test_at019_unposted_transactions_do_not_affect_balances` (+ `test_at019b_void_transactions_do_not_affect_balances`) | PASSED ×2 |
| AT-020 | `test_at020_money_columns_are_bigint_and_sums_are_exact` | PASSED |

### Evidence of database rejecting unbalanced posting (AT-014)

AT-014b bypasses the application entirely — it inserts a draft transaction with unbalanced journal lines (debit 5,000 / credit 4,000), then sets `status='posted'` directly via SQL and commits. The **deferred constraint trigger** raises at COMMIT:

```
psycopg.errors.RaiseException: Transaction <uuid> is marked posted but journal entries are
not balanced (debits 5000, credits 4000)
```

The transaction stays `draft` after rollback. AT-014c additionally proves a posted transaction with fewer than two journal lines is rejected at commit. AT-014a proves the controlled `post_transaction()` function raises before any status change. No unbalanced posting path reaches a committed state.

### Outstanding defects

- None open.
- Fixed during this milestone (documented in `docs/DECISIONS.md`):
  - the supplied balance view leaked unposted amounts into balances (`t.id IS NULL` LEFT JOIN miss evaluated against transaction status) — fixed and regression-pinned by AT-019;
  - the supplied migration failed on a fresh database (missing `UNIQUE (owner_id, id)` on `behavior_profiles` and `insights` required by composite same-owner FKs) — fixed.

### Known limitations

See `docs/DECISIONS.md` (Known limitations): negative asset balances are permitted (no overdraft rule in spec), asset code allocation serialised per owner, deferred trigger validates rows touched in the current commit, `schema_migrations` writable by `pfi_app` (bookkeeping only).

### Architectural decisions

- `docs/DECISIONS.md` D1–D14, including RLS design (`app.current_owner_id` session context, fail closed), the deferred constraint trigger, the header-amount invariant, currency consistency guards, inactive-account transfer protection, and the migration runner/rollback strategy.

### Verification log

Independent re-verification runs (fresh clone, fresh database, every claim re-executed):

**Run A — Milestone 1 implementation run (2026-12-12, feature branch before merge).** Initial development run: 23/23 tests passed on a fresh PostgreSQL 18.6 database. Superseded by the re-verification runs below, which repeat the full procedure against the merged `main`.

**Run B — independent re-verification of merged `main` (2026-12-12).**
Environment: Python 3.12.16 / pytest 9.0.2 / psycopg 3.3.10; PostgreSQL **18.6** (embedded distribution via `scripts/start_dev_db.py`); fresh clone of `main` at merge commit `1ee439504651ec9c998be1510e9e3130b69afbc7`.

| Step | Command (abbreviated) | Result |
|---|---|---|
| Fresh migration apply | `apply_migrations.py --ensure-db` (db `pfi_dev`) | `Applied 1 migration(s): 001_initial_schema.sql` |
| Idempotency | re-run same command | `No pending migrations.` |
| Seed + re-run | `seed_initial_accounts.py` | owner + MTN MoMo Wallet 1/2 + Physical Cash, all balance 0; second run creates a fresh owner cleanly |
| Rollback round trip | `apply → rollback → table count → re-apply` | rollback leaves only `schema_migrations`; re-apply restores schema |
| Acceptance suite | `PFI_TEST_DSN=… PFI_TEST_DB=pfi_test python -m pytest -v` | **23 passed, 0 failed, 0 skipped** (0.57s) |
| Direct SQL unbalanced-posting evidence | evidence script: draft tx debit 5,000 / credit 4,000 → direct `status='posted'` flip → COMMIT | `COMMIT REJECTED: Transaction <uuid> is marked posted but journal entries are not balanced (debits 5000, credits 4000)` — context `PL/pgSQL function enforce_posted_transaction_balances()`; transaction remains `draft` after rollback |
| Derived balance evidence | `post_transaction` of balanced 2,550 expense | `financial_account_balances` returns `-2550` exactly (integer arithmetic) |
| Spec provenance | byte-diff `docs/spec/*` vs engineering package v0.1 | all 9 documents identical; preserved migration identical except its documented provenance header note |

Both runs executed in this repository's documented workflow; no test result above was assumed from prior state.

## Deferred work

- Telecel Cash ingestion (account may exist as inactive; ingestion stays off).
- SMS capture platform work, predictive ML, adaptive prompts, full frontend (later milestones per spec).
- Production hosting / authentication provider (open decision in the package README); no credentials are stored in this repository.

## Next recommended task

Milestone 2 — Acquisition foundation: source adapter interface, manual cash transaction service, `source_messages`/`parser_runs` persistence with the synthetic MTN fixture parser, idempotency/duplicate detection (the partial index on `(owner_id, external_reference)` is already in place), and the review queue; exit criteria AT-030..AT-038.
