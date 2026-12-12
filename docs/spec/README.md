# Personal Financial & Behavioural Intelligence System
## Engineering handoff package — v0.1

**Purpose:** Personal-use-first financial accounting and behavioural intelligence system.  
**Initial currency:** GHS, stored as integer pesewas.  
**Initial wallets:** Two distinct MTN MoMo accounts on one Android/iOS device (device OS and SMS formats not yet confirmed).  
**Initial manual account:** Physical cash.  
**Deferred account:** Telecel Cash on a second, rarely used phone.

This package converts the project decisions into an implementation target for the engineering agent. It is a starting specification, not evidence that anything has already been implemented or deployed.

## Package contents

| File | Purpose |
|---|---|
| `PRODUCT_SPEC.md` | Product purpose, users, scope and workflows |
| `DATA_MODEL.md` | Canonical entities, relationships and data contracts |
| `ACCOUNTING_RULES.md` | Ledger invariants, transaction treatment and reconciliation |
| `INGESTION_SPEC.md` | SMS/manual acquisition pipeline and parser contract |
| `BEHAVIORAL_INTELLIGENCE.md` | Behavioural model, adaptive prompts and evaluation loop |
| `ACCEPTANCE_TESTS.md` | Required functional, security and accounting tests |
| `IMPLEMENTATION_PLAN.md` | Milestones, sequencing and definition of done |
| `AGENT_HANDOFF.md` | Exact first assignment for the engineering agent |
| `migrations/001_initial_schema.sql` | PostgreSQL starting migration |

## Non-goals for v0.1

- No commercial multi-tenant product work beyond sound owner isolation.
- No bank API integration.
- No Telecel SMS ingestion.
- No assumption that SMS inbox access is available on the current phone.
- No autonomous prompt rewriting without versioning and evaluation.
- No opaque machine-learning predictions before sufficient data exists.
- No claim that cash spending is complete unless entered.

## Important implementation principle

The accounting ledger is the source of truth for money. Behavioural observations and AI interpretations enrich that record but cannot alter accounting facts. Unknown or ambiguous source messages enter a review queue; the system must not invent transactions.

## Decisions still intentionally open

1. Phone A operating system and exact MTN SMS formats.
2. Whether the application will be native Android, a companion capture utility, or an import-first workflow.
3. Final hosting and authentication provider.
4. AI provider/model and operating cost limits.

These open decisions must not block implementation of the portable PostgreSQL schema, ledger engine, manual cash entry, parser interface, or test harness.
