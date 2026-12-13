# Personal Finance Intelligence

Personal-use financial accounting and behavioural intelligence system. The accounting ledger is the source of truth for money; behavioural observations and AI interpretations enrich that record but never alter accounting facts.

**Base currency:** GHS, stored as integer pesewas (`amount_minor`, `bigint`).  
**Initial accounts:** MTN MoMo Wallet 1, MTN MoMo Wallet 2, Physical Cash. Telecel Cash is deferred (the schema supports an inactive account with ingestion disabled).

## Start here

- [Agent Guide](AGENT_GUIDE.md) — mandatory reading order, execution rules and current authorised task.
- [Project Handoff](docs/PROJECT_HANDOFF.md) — product intent, implementation truth, milestone status, constraints and source-of-truth map.
- [Implementation Status](IMPLEMENTATION_STATUS.md) — current milestone, branch, migration status and test evidence.
- [Implementation Decisions](docs/DECISIONS.md) — recorded technical decisions and deviations.

## Product specification

The original engineering handoff package v0.1 is preserved under [docs/spec/](docs/spec/):
product, data model, accounting rules, ingestion, behavioural intelligence, acceptance tests and implementation plan.

## Current status

M1 accounting, M2 transaction-data acquisition and M3 purchase/behavioural foundations are merged. M3 was merged in PR #6 and post-merge verified at 106 passing tests; PR #7 records the verification and the delivery order.

**Next authorised target:** M6, a usable Windows desktop application over the existing PostgreSQL backend and Python services. Windows desktop first, test with real personal financial activity, Android Studio client later. See [GitHub Issue #8](https://github.com/ddelaraiye/personal-finance-intelligence/issues/8).

## Repository layout

| Path | Purpose |
|---|---|
| `AGENT_GUIDE.md` | Agent operating instructions and read order |
| `docs/PROJECT_HANDOFF.md` | Consolidated product and engineering handoff |
| `docs/spec/` | Original product and engineering requirements |
| `db/migrations/` | Versioned PostgreSQL migrations and rollback scripts |
| `app/` | Python access/services: ledger, ingestion and purchases |
| `tests/` | Acceptance tests against a fresh test database |
| `scripts/` | Migration runner, seed and development tooling |
| `IMPLEMENTATION_STATUS.md` | Execution record and evidence references |

## Transaction-data acquisition (M2)

The acquisition pipeline lives in `app/ingestion/`: an OS-neutral source
adapter contract, a synthetic MTN MoMo fixture parser (`mtn_sms_v0`), two-layer
duplicate detection (content fingerprint + provider reference), a review
queue for ambiguous messages, and an idempotent manual cash service. This is
financial-event data acquisition, not customer acquisition. It uses synthetic
fixtures only — no production SMS capture, and real parser patterns require
verified redacted samples (see `docs/spec/INGESTION_SPEC.md` and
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
- Application connections use the `pfi_app` role and MUST set the session variable `app.current_owner_id` before querying. With no owner context, queries return no rows (fail closed).
- Posted transactions and their journal entries are immutable at the database level; corrections are reversals, never edits or deletes.
- A database-level deferred constraint trigger enforces that every posted transaction balances, even if application code bypasses the controlled posting function.

## Secrets and privacy

No credentials, personal financial data or unredacted transaction messages are committed. All test data is synthetic.
