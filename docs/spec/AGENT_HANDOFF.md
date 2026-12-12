# Engineering Agent Handoff — First Assignment

## Objective

Inspect the existing development environment and implement Milestone 1: a reliable PostgreSQL accounting foundation for the personal financial and behavioural intelligence system.

This is not an instruction to build the entire app. Do not start UI polish, production SMS capture, ML or commercial multi-user features.

## Required first actions

1. Inspect the existing repository, branch, recent commits, runtime, dependency manager, database setup and test framework.
2. Identify existing reusable code. Do not overwrite or scaffold over working code without justification.
3. Read this package, especially `DATA_MODEL.md`, `ACCOUNTING_RULES.md` and `ACCEPTANCE_TESTS.md`.
4. Report any contradictions or schema risks before making irreversible changes.
5. Implement the initial migration and ledger services.
6. Run the tests against a fresh database.
7. Return an evidence-based implementation report.

## Required Milestone 1 deliverables

- PostgreSQL migration for identity, ledger accounts, financial accounts, transactions and journal entries.
- Owner-safe relationships and constraints.
- Controlled posting function/service.
- Database-level enforcement that posted transactions balance.
- Transfer and reversal support.
- Balance query/view derived from journal entries.
- Automated tests for AT-001 through AT-020.
- Setup instructions and exact test commands.

## Design constraints

- Currency initially GHS.
- Store amounts as integer pesewas.
- Two distinct MTN wallets must be supported for one owner.
- Physical cash is a separate financial account.
- Telecel may be represented as inactive but is not an ingestion target yet.
- Transfers between owned accounts are not income or expenditure.
- Fees are separate expenses.
- Reversals preserve original records.
- Pending and unclassified events do not affect confirmed balances.
- No floating-point money arithmetic.
- Every user-owned record must be owner-scoped.
- Do not assume actual MTN SMS formats or device OS.

## Implementation discretion

You may choose appropriate naming refinements, SQL functions, indexes and test tooling if they preserve the requirements. Document deviations and rationale. Prefer a portable PostgreSQL implementation.

Do not add technologies merely because they are fashionable. Do not introduce Kubernetes, microservices or an ML service for this milestone.

## Required report format

1. Environment inspected
2. Existing code reused
3. Files created/modified
4. Migration result
5. Tests executed (commands and pass/fail counts)
6. Evidence of database rejecting unbalanced posting
7. Known limitations
8. Risks / decisions requiring the owner's input
9. Exact next recommended task

Do not claim success for any unexecuted test or unimplemented feature. If blocked, report the precise blocker and continue with independent work where possible.
