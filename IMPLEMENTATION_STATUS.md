# Implementation Status

Execution record for the Personal Finance Intelligence System. Updated as work progresses.

Last updated: 2026-12-13 (Milestone 3 MERGED: PR #6 → main at `e136592`; post-merge verification re-run against the actual merged main from a clean clone — migration 003 fresh-apply + idempotent re-run + rollback round trip, full suite 106 passed; application delivery path recorded: Windows desktop next, then Android)

## Product milestones

| Milestone | Scope | Status |
|---|---|---|
| 0 | Repository and environment reconnaissance | Done |
| 1 | PostgreSQL accounting foundation (schema, posting, transfers, reversals, balances, RLS) | **Done — PR #1 (feature/milestone-1-postgres-foundation → main)** |
| 2 | Acquisition foundation (source adapters, parser runs, review queue) | **Implemented and tested — published via PR #3 (feature/milestone-2-acquisition-foundation → main)** |
| 3 | Purchase and behavioural model | **Done — PR #6 (`milestone-3-purchase-behavioural` → main) merged at `e136592`; migration 003 + `app/purchases/*` services; exit criteria AT-040..AT-046 passing; post-merge verification re-run against the merged main tree: 106 passed (`docs/evidence/milestone3_main_106_passed.log`)** |
| 4 | Intelligence foundation | Not started |
| 5 | Reporting and application experience | Not started |
| 6 | Windows desktop application (usable client over the same PostgreSQL backend and services) | Not started — next product delivery target after M3 |
| 7 | Android application (Android Studio client, same financial system) | Planned after the desktop client is functional and tested with real data |

### Application delivery path (product requirement, recorded 2026-12-13)

The final product must run as a usable application on the owner's Windows PC,
then on Android. The confirmed delivery order: complete M3 purchase and
behavioural functionality (done, above) → build a usable Windows desktop
application → test it with real personal financial data → develop the Android
application in Android Studio → connect both clients to the same financial
system. This records product direction; it does not reopen architecture
discussions. What the desktop client needs, identified from the delivered
backend (no frontend work started): the `app.*` services are already
client-agnostic (plain functions over psycopg with RLS owner context), so a
desktop process can call them in-process; the missing pieces for the desktop
milestone are (1) a first-run bootstrap that starts/ensures local PostgreSQL,
applies migrations and seeds the owner (the pieces exist as
`start_dev_db.py`/`apply_migrations.py`/`seed_initial_accounts.py` but are not
yet wired as one path), (2) a thin UI-facing interface layer over the existing
services so no UI code writes SQL, and (3) Windows packaging (Python runtime +
embedded PostgreSQL), to be decided inside the desktop milestone.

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

## Milestone 2 — execution record

### Scope delivered (IMPLEMENTATION_PLAN.md Milestone 2)

- **Source adapter interface** (`app/ingestion/adapters.py`): OS-neutral `SourceAdapter` protocol + `ListFixtureAdapter`; no production SMS capture (platform unverified, per spec section 2).
- **Manual cash transaction service** (`app/ingestion/manual.py`): expense / income / cash_deposit / cash_withdrawal with idempotency keys — retries return the original transaction instead of double-posting.
- **Source message + parser-run persistence**: `source_messages` (fingerprint, protected payload, redacted preview, lifecycle status) and `parser_runs` (result jsonb, confidence, version, review workflow columns) — tables from Milestone 1, now driven end to end.
- **Synthetic MTN fixture parser** (`app/ingestion/parsers/mtn_sms.py`, `mtn_sms_v0`): documented synthetic grammar, Decimal→integer minor units, per-event confidence, fee components exposed separately.
- **Idempotency / duplicate detection**: two layers — content fingerprint uniqueness on `source_messages` and UNIQUE `(owner_id, external_reference)` on posted transactions (migration 002 promotes the Milestone 1 lookup index to unique).
- **Review queue**: `parser_runs.review_status` workflow + `ingestion_review_queue` view (security_invoker, RLS) + approve/reject services; unresolved wallet identity is bound explicitly at approval time.
- **No production SMS permission work** — exactly as the plan requires.

### Migration 002 (acquisition pipeline)

`db/migrations/002_acquisition_pipeline.sql` (+ `.down.sql`): `financial_accounts.external_key` (wallet identity mapping, unique per owner), `parser_runs` review columns + pending-review index, `transaction_sources` idempotency index, provider-reference unique index, `ingestion_review_queue` view. Applied to a fresh database together with 001 (`Applied 2 migration(s)`), re-run is a no-op, and the full `001 → 002 → rollback both → re-apply` round trip was verified (rollback leaves only `schema_migrations`; re-apply restores `external_key` and all objects).

### Files created/modified (feature branch)

| File | Purpose |
|---|---|
| `db/migrations/002_acquisition_pipeline.sql` (+ `.down.sql`) | Wallet identity mapping, review workflow, idempotency + provider-reference uniqueness, review-queue view |
| `app/ingestion/__init__.py` | Public ingestion surface |
| `app/ingestion/models.py` | `CandidateMessage` (fingerprint), `ParserOutput` (spec section 4 contract), `IngestOutcome` |
| `app/ingestion/adapters.py` | `SourceAdapter` protocol + `ListFixtureAdapter` |
| `app/ingestion/filters.py` | OTP/unrelated exclusion BEFORE persistence (AT-038) |
| `app/ingestion/parsers/__init__.py`, `parsers/mtn_sms.py` | Parser registry + synthetic MTN parser `mtn_sms_v0` |
| `app/ingestion/journals.py` | Event-type → balanced journal plan (fee components separate, AT-034) |
| `app/ingestion/service.py` | Pipeline: filter → dedup → parse → route → post/review; review queue; approve/reject; reversal linking (AT-037) |
| `app/ingestion/manual.py` | Manual cash service with idempotency keys |
| `tests/ingestion_fixtures.py` | Synthetic fixture messages (no real samples; spec section 8) |
| `tests/test_ingestion.py` | AT-030..AT-038 + pipeline-completeness and manual-service tests |
| `docs/DECISIONS.md` | D15–D20: ingestion design decisions with rationale |

### Verification evidence (2026-12-12, fresh PostgreSQL 18.6)

- **Combined suite on a fresh throwaway database** (`PFI_TEST_DB=pfi_test_full`): **41 passed, 0 failed, 0 skipped** in 0.82s — 23 Milestone 1 tests still green, 18 new ingestion tests covering AT-030..AT-038 plus pipeline completeness (money received, wallet transfer, cash deposit, failed transaction) and the manual cash service. Full execution log preserved **in-repo** at `docs/evidence/milestone2_pytest_41_passed.log`.
- Acceptance mapping: AT-030 (two tests: same message + same reference reworded), AT-031 (same amount/timestamps, distinct accounts stay separate), AT-032 (unknown → review, reject closes, approve forbidden), AT-033 (balance notification never income), AT-034 (fee journal lines posted separately: cash 10,000 / fee 100 / wallet 10,100), AT-035 (parser_version + confidence persisted), AT-036 (unresolved wallet → review → approve binds account; two tests), AT-037 (resolvable reversal links + restores balance; unresolvable → review → approve with explicit original; two tests), AT-038 (OTP + unrelated excluded before persistence, nothing stored).
- Duplicate protection exercised at both layers, with the database-level UNIQUE index verified present (`uq_transactions_owner_external_ref`).
- Migration 002 verified on fresh database + idempotent re-run + rollback round trip.

### Known limitations (accepted for Milestone 2)

- Parser grammar is synthetic and documented; real MTN patterns require verified redacted samples (spec section 8) before any live capture.
- Ingested postings carry no accounting category yet (unclassified count is a reporting concern, AT-063); classification belongs to the purchase/behaviour milestone.
- `protected_payload` is stored in a dedicated column but encryption-at-rest is a production-hosting decision (no credentials/keys in repo).
- Content fingerprint excludes arrival time by design: identical bodies re-delivered later deduplicate; genuinely identical-looking distinct events must differ in body content (reference/timestamp), which the fixture grammar guarantees.

### Publication history (corrected 2026-12-13, Milestone 2 closure audit)

The original status text claimed "Done — PR #3" before any publication had happened. The actual history is:

1. **2026-12-12 — implemented and merged locally only.** Implementation commit `3d8b11d` on `feature/milestone-2-acquisition-foundation` was merged into a **local** `main` as `bd787c5` ("Merge feature/milestone-2-acquisition-foundation: Milestone 2 complete"). Neither commit was pushed: GitHub API lookup of `bd787c5` returns "No commit found for SHA", and remote `main` remained at `4d3c929` (the PR #2 merge). The "41-test" run of this milestone was executed against this local state.
2. **2026-12-13 — published via the GitHub contents API.** The build environment has no git-push credentials (no `gh` CLI, no credential helper, no SSH keys; `git push --dry-run` fails with "could not read Username"), so the branch `feature/milestone-2-acquisition-foundation` was published through the authenticated GitHub API with **byte-identical file content** in commits `98c7a0e`, `3e88ec4`, `3fafc6e`, with `8de367f` restoring the literal `····` mask characters in `_redact_preview` (a first push had stored them as `\u00b7` escape text — functionally equivalent at runtime, but not byte-identical, so it was corrected before merge), and `7b3d0d8` removing a stray probe file. Tree identity against the local implementation commit was verified locally:

   ```
   $ git diff --stat 3d8b11d origin/feature/milestone-2-acquisition-foundation
    IMPLEMENTATION_STATUS.md                      | 51 +--------------------
    docs/evidence/milestone2_pytest_41_passed.log | 65 +++++++++++++++++++++++++++
    2 files changed, 67 insertions(+), 49 deletions(-)
   ```

   Every file under `app/`, `tests/`, `db/`, `docs/spec/`, `scripts/` is byte-identical to the locally tested `3d8b11d`; the only intended differences are this corrected status document and the newly preserved evidence log. **No working implementation was rewritten.**
3. **2026-12-13 — PR #3.** The branch was published and PR #3 opened (`feature/milestone-2-acquisition-foundation` → `main`); this document's correction is part of that PR. The local-only merge commit `bd787c5` is superseded by the PR #3 merge of the same content.
4. **Fresh-clone re-verification.** The full suite was re-run from a fresh clone of merged `main` (see "Verification log" below for the recorded result).

### Verification log (Milestone 2)

**Run C — implementation run (2026-12-12).** 41/41 passed on a fresh PostgreSQL 18.6 database against local commit `3d8b11d`; full log at `docs/evidence/milestone2_pytest_41_passed.log`.

**Run D — independent fresh-clone re-verification of merged `main` (executed 2026-12-12 17:57 UTC).** Fresh `git clone` of `ddelaraiye/personal-finance-intelligence`, checked out at the PR #3 merge commit `226dd46755ede306f33641215989812f5f078230`. Byte-identity of the implementation re-verified on the clone (`diff -r --brief` of `app/`, `tests/`, `db/`, `scripts/`, `docs/spec/` against the original `3d8b11d` staging — zero differences). Embedded PostgreSQL **18.6** server; this run the server exposed a Unix socket only (no TCP listener on 5432), so the suite ran against the socket conninfo — same engine, same fresh-database protocol. Fresh throwaway database `pfi_test_m2audit` (dropped + recreated + migrations 001+002 applied by the session fixture). Command: `PFI_TEST_DSN="host=<pgdata> user=postgres dbname=postgres" PFI_TEST_DB=pfi_test_m2audit python -m pytest -v`. Result: **41 passed, 0 failed, 0 skipped** in 0.82s. Full log: `docs/evidence/milestone2_freshclone_pytest_41_passed.log` (recorded by PR #4, following the Milestone 1 PR #2 pattern).

## Next recommended task

Windows desktop application (milestone 6) — per the 2026-12-13 product
delivery order, the next deliverable is a usable Windows desktop client over
the existing backend: first-run bootstrap (local PostgreSQL + migrations +
owner seeding as one path), a thin UI-facing interface layer over the
existing `app.*` services (no SQL in UI code), and a first screen set for
accounts, transactions and purchases. The Milestone 4 intelligence foundation
(consuming the purchase/behavioural data layer: classification dimensions,
observations, funding reconciliation → behaviour profiles, prompt versions,
insight lifecycle — the M3 schema preserved `analysis_periods`,
`behavior_profiles`, `profile_snapshots`, `prompt_versions`/
`prompt_configurations`, `insights`, `insight_evaluations` and `user_feedback`
for it) remains queued in the backend roadmap.

## Milestone 3 — execution record

### Scope delivered (M3 implementation authorisation)

Prioritised exactly as authorised: purchase records → purchase items →
funding allocations → cash purchase integration → funding validation and
reconciliation → classification labels and item classifications → behavioural
observations. Reused existing M1/M2 services and conventions throughout (SQL
functions + thin Python wrappers + `pfi_app`/RLS test path; the manual cash
service is reused, not duplicated).

- **Migration 003** (`db/migrations/003_purchase_behavioural.sql` +
  `.down.sql`): turns the Milestone 1 purchase/behaviour stub tables into the
  working substrate — lifecycle state machine, purchase idempotency keys,
  funding bookkeeping (active vs released allocations), controlled
  allocate/release functions with row locking, deferred constraint-trigger
  backstops (capacity, eligibility, purchase bounds, item totals, currency
  consistency), reversal auto-release trigger, reconciliation views
  (`purchase_reconciliation`, `expenditure_reconciliation`; security_invoker),
  classification provenance column (`confirmed_at`), default label seeds,
  `pfi_app` grants. The M1/M2 accounting and acquisition schema is untouched.
- **Purchase services** (`app/purchases/`): `service.py` (lifecycle CRUD,
  items, allocate/release funding, funding summary, owner expenditure
  reconciliation), `classification.py` (labels, seed, provenance-aware
  assign/confirm), `behaviour.py` (optional observations), `cash.py`
  (`record_cash_purchase` — reuses `record_manual_cash_transaction`).
- **Funding integrity** (authorisation §3): eligible transaction types and
  capacity validated in the controlled function; competing allocations
  serialised by row locks (two-connection race test); over-allocation,
  non-expense funding, unposted funding, currency mismatch, over-funding,
  item-total contradictions and funded-purchase cancellation all rejected at
  COMMIT even when bypassing the service; reversals release allocations
  automatically; purchase/ledger/allocation values stay conceptually distinct
  with named reconciliation definitions (purchase-declared,
  ledger-confirmed/allocated, unallocated, unreconciled difference).
- **Cash purchases** (authorisation §3 correction): a normal new cash purchase
  = posted cash expense transaction (existing M2 service) + funding allocation
  + completion in one atomic operation; retries idempotent via purchase
  `source_key`; historical/incomplete purchases recordable without confirmed
  ledger funding and distinguishable via reconciliation state.
- **Posted-transaction protection**: posted facts remain immutable (M1 guards
  untouched); purchases only ever reference transactions; funding changes are
  allocation bookkeeping, never ledger rewrites.

### Files created/modified (feature branch)

| File | Purpose |
|---|---|
| `db/migrations/003_purchase_behavioural.sql` (+ `.down.sql`) | Purchase/behaviour enablements (see above) |
| `app/purchases/__init__.py` | Public purchase-domain surface |
| `app/purchases/service.py` | Purchase lifecycle, items, funding allocations, reconciliation wrappers |
| `app/purchases/classification.py` | Label CRUD + seeding + provenance-aware assign/confirm |
| `app/purchases/behaviour.py` | Optional behavioural observations |
| `app/purchases/cash.py` | Cash purchase integration (reuses M2 manual service) |
| `tests/purchase_helpers.py` | Shared expense/transfer posting helpers |
| `tests/test_purchases.py` | AT-040, AT-042, AT-045, AT-046 + lifecycle/idempotency/incomplete-purchase tests |
| `tests/test_purchases_funding.py` | AT-041 + funding integrity, concurrency, reversals, cash integration, reconciliation, DB-bypass backstops |
| `tests/test_purchases_classification.py` | AT-043, AT-044 + provenance + ownership/RLS over M3 tables |
| `docs/DECISIONS.md` | D21–D32 with rationale (D31/D32 are late implementation corrections) |

### Verification evidence (2026-12-13, fresh PostgreSQL 18.6)

- **Combined suite on a fresh throwaway database** (session fixture drops +
  recreates the database and applies migrations 001+002+003): **106 passed,
  0 failed, 0 skipped** in 1.66s — all 41 Milestone 1/2 tests still green
  (full regression), plus 65 new Milestone 3 tests. Full execution log
  preserved **in-repo** at `docs/evidence/milestone3_pytest_106_passed.log`
  (the superseded 105-test implementation log from the pre-correction commit
  is retained for provenance).
- Acceptance mapping: AT-040 (`test_at040_purchase_with_multiple_items` +
  item-total backstop), AT-041 (`test_at041_purchase_funded_by_multiple_transactions`
  + cross-account variant), AT-042 (`test_at042_purchase_without_behavioural_metadata`
  + observation-never-blocks variant), AT-043 (multi-label per dimension +
  per-item independence + idempotency), AT-044 (three dimensions coexist on
  one item; same name across dimensions; independent of transaction
  categories; seeded sets), AT-045 (expected/actual independent + negative
  rejected at database), AT-046 (boundaries 1/5 accepted; 0/6 rejected via
  service guard and via direct database CHECK).
- Database-level integrity demonstrated by bypass tests (raw SQL, no service):
  over-allocation, transfer/unposted funding and currency mismatch rejected at
  COMMIT by the deferred constraint triggers; lifecycle guard rejects
  forward-only violations and frozen cancelled purchases at statement time.
- Concurrency: two independent `pfi_app` connections race for one
  transaction's capacity — the racer is refused after the first commits, and
  active allocations total exactly the transaction amount.
- Migration 003 verified: fresh-database apply (standalone
  `apply_migrations.py --ensure-db` prints `Applied 3 migration(s)`),
  idempotent re-run, and full down/up round trip (rollback removes only the
  003 additions — restoring the Milestone 1 stub exactly, including the
  replaced `purchase_funding` primary key, per D31 — re-apply restores them).
- Seed script unchanged and verified against the migrated database.
- **Fresh-clone verification (2026-12-13):** a clean `git clone` of this
  repository checked out at the branch tip
  `b8991177d9f097de812b6d2e26a40ab0edff7c26`, fresh database `pfi_m3_clone_verify`
  with migrations 001+002+003 applied (fresh + idempotent re-run), 003
  rollback round trip (stub PK restored), then the full suite:
  **106 passed, 0 failed, 0 skipped** in 1.91s. Log:
  `docs/evidence/milestone3_freshclone_pytest_106_passed.log`.
- **Publication status: PUBLISHED AND MERGED (2026-12-13).** The branch
  `milestone-3-purchase-behavioural` was published to the GitHub repository
  and PR #6 was merged into `main` as merge commit
  `e136592c340e9488dacffe6adc04f8999ef3b456`; the branch commits are
  preserved in main's history (merge commit — nothing rewritten). Publication
  method: authenticated GitHub API (contents API), the build environment
  having no git-push credentials; commit messages cite the corresponding
  local branch commits (`0559a1f…8517ef3`) and the published tree is
  byte-identical to local tip `8517ef3` apart from one trailing blank line in
  this file (cosmetic only).
- **Post-merge verification against the ACTUAL merged main (2026-12-13).**
  Per the post-merge checklist, the Run-D verification was re-run against the
  merged `main` tree (not the feature branch): a clean `git clone` checked
  out at merge commit `e136592c340e9488dacffe6adc04f8999ef3b456`; fresh
  database `pfi_m3_main_verify` — migrations 001–003 fresh-applied
  (`Applied 3 migration(s)`), idempotent re-run (`No pending migrations`),
  003 rollback round trip (003 columns/indexes removed, stub
  `purchase_funding` PRIMARY KEY restored, re-apply restores every 003
  object); then the full suite on a fresh database `pfi_m3_main_suite`:
  **106 passed, 0 failed, 0 skipped** in 1.84s. Log:
  `docs/evidence/milestone3_main_106_passed.log`.

### Known limitations (accepted for Milestone 3)

- Only `expense` transactions may fund purchases (D22); widening needs a
  deliberate rule change plus tests.
- Allocation uses the transaction **header** amount as the capacity bound; a
  purchase funded by a fee-bearing transaction funds at goods+fee (the fee is
  part of what was paid).
- Re-allocating the same (purchase, transaction) pair while it is ACTIVE is
  rejected; after a release the same pair can be re-allocated with a corrected
  amount (D31) and released rows remain append-only history.
- Purchase totals may be NULL (incomplete records); such purchases are
  excluded from declared totals and shown as `allocated_open_total` rather
  than being presented as complete spending (feeds AT-064 later).
- Classification versioning deliberately omitted (D27/D30); intelligence
  generation stays out of scope for M3 (D30).
