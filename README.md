# Personal Finance Intelligence

Personal-use financial accounting and behavioural intelligence system. The accounting ledger is the source of truth for money; behavioural observations and AI interpretations enrich that record but never alter accounting facts.

**Base currency:** GHS, stored as integer pesewas (`amount_minor`, `bigint`).  
**Initial accounts:** MTN MoMo Wallet 1, MTN MoMo Wallet 2, Physical Cash. Telecel Cash is deferred (the schema supports an inactive account with ingestion disabled).

## Status

See [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) for the current milestone, branch, migration status and test evidence.

- Product specification: [docs/spec/](docs/spec/) — engineering handoff package v0.1, imported verbatim.
- Implementation decisions and deviations: [docs/DECISIONS.md](docs/DECISIONS.md).

## Repository layout

| Path | Purpose |
|---|---|
| `docs/spec/` | Product spec, data model, accounting rules, acceptance tests, implementation plan |
| `db/migrations/` | Versioned PostgreSQL migrations (+ `*.down.sql` rollback scripts) |
| `app/` | Minimal Python access layer (psycopg 3): ledger + ingestion pipeline |
| `tests/` | Acceptance tests (AT-xxx) executed against a fresh test database |
| `scripts/` | Migration runner, seed and dev tooling |
| `IMPLEMENTATION_STATUS.md` | Execution record: milestones, evidence, defects, next tasks |

## Ingestion (Milestone 2)

The acquisition pipeline lives in `app/ingestion/`: an OS-neutral source
adapter contract, a synthetic MTN MoMo fixture parser (`mtn_sms_v0`), two-layer
duplicate detection (content fingerprint + provider reference), a review
queue for ambiguous messages, and an idempotent manual cash service. It uses
synthetic fixtures only — no production SMS capture, and real parser patterns
require verified redacted samples (see `docs/spec/INGESTION_SPEC.md` and
`docs/DECISIONS.md` D15–D20).

## Quickstart

Requires Python 3.11+ and a reachable PostgreSQL server (tested on PostgreSQL 18).

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt

# Optional helper: start a local PostgreSQL server without a system install
.venv/bin/python scripts/start_dev_db.py

# Apply migrations to a database
PFI_DSN="postgresql://postgres@localhost:5432/pfi_dev" .venv/bin/python scripts/apply_migrations.py

# Seed a dev owner with the initial accounts (MTN MoMo Wallet 1/2, Physical Cash)
PFI_DSN="postgresql://postgres@localhost:5432/pfi_dev" .venv/bin/python scripts/seed_initial_accounts.py

# Run the acceptance test suite against a fresh throwaway database
PFI_TEST_DSN="postgresql://postgres@localhost:5432/postgres" .venv/bin/pytest -v
```

## Security model

- Every user-owned row carries `owner_id`; row level security is enabled on all owner-scoped tables.
- Application connections use the `pfi_app` role and MUST set the session variable `app.current_owner_id` (e.g. `SELECT set_config('app.current_owner_id', '<uuid>', false)`) before querying. With no owner context, queries return no rows (fail closed).
- Posted transactions and their journal entries are immutable at the database level; corrections are reversals, never edits or deletes.
- A database-level deferred constraint trigger enforces that every posted transaction balances, even if application code bypasses the controlled posting function.

## Secrets and privacy

No credentials, personal financial data or unredacted transaction messages are committed. All test data is synthetic.
