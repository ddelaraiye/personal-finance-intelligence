# Implementation Plan

## Guiding sequence

Database first, data integrity second, acquisition third, behavioural intelligence fourth, user experience alongside validated capabilities.

## Milestone 0 — Repository and environment reconnaissance

Deliver:
- repository/runtime inventory
- current stack and dependency report
- database availability
- test framework
- deployment assumptions
- risks and recommended minimal path

Do not rewrite or scaffold over an existing project before inspecting it.

## Milestone 1 — PostgreSQL foundation

Deliver:
- migration `001_initial_schema.sql`
- identity and owner relationships
- chart of accounts
- financial accounts
- transactions
- journal entries
- database-level balance enforcement
- posting/reversal functions
- account balance query/view
- migration rollback strategy where practical

Exit criteria:
- AT-001 through AT-020 pass or have explicitly documented blockers.
- SQL migration applies cleanly to a fresh database.
- A test demonstrates database rejection of unbalanced posting.

## Milestone 2 — Acquisition foundation

Deliver:
- source adapter interface
- manual cash transaction endpoint/service
- source message and parser-run persistence
- synthetic MTN fixture parser
- idempotency and duplicate detection
- review queue
- no production SMS permission work until device/platform details are verified

Exit criteria:
- AT-030 through AT-038 pass using synthetic fixtures.

## Milestone 3 — Purchase and behavioural model

Deliver:
- purchase and purchase-item records
- classification dimensions
- behaviour observation capture
- optional enrichment workflow

Exit criteria:
- AT-040 through AT-046 pass.

## Milestone 4 — Intelligence foundation

Deliver:
- analysis period records
- behaviour profile and snapshots
- insight generation interface
- evaluation model
- prompt versioning/configuration
- rollback support

Initially use transparent rules/statistics where possible. AI integration must be behind an interface and must not be required for ledger correctness.

Exit criteria:
- AT-050 through AT-058 pass.

## Milestone 5 — Reporting and application experience

Deliver:
- account and transaction views
- manual entry UI
- weekly report
- completeness indicators
- basic trend charts
- later annual Wrapped report

Exit criteria:
- AT-060 through AT-064 pass.

## Engineering standards

- Prefer the smallest reliable stack compatible with existing infrastructure.
- Reuse an existing repository and working patterns where appropriate.
- Keep secrets out of source control.
- Use migrations, not ad hoc production SQL.
- Include tests with every feature.
- Keep business logic out of UI components.
- Add structured logs with sensitive values redacted.
- Document setup and reproducible test commands.
- Report what was actually run and what remains unverified.
