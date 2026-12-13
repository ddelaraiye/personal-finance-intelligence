# Project Handoff — Personal Finance Intelligence

**Canonical project:** Personal Finance Intelligence System  
**Repository:** [ddelaraiye/personal-finance-intelligence](https://github.com/ddelaraiye/personal-finance-intelligence)  
**Product description:** Personal-use-first financial accounting and behavioural intelligence system  
**Currency:** GHS, stored as integer pesewas  
**Status date:** 2026-12-13  
**Current repository baseline:** `main` at `3f9b939f43dc4ae6e47421963f67672a6549b8f3`

## 1. Product intent

This is not merely an expense tracker. It is a personal financial system that captures financial events with low effort, maintains an accurate and auditable ledger, enriches purchases with optional behavioural context, and eventually evaluates whether recommendations improve subsequent outcomes.

The central product rule is non-negotiable:

> The accounting ledger is the source of truth for money. Behavioural observations and AI interpretations may enrich the record, but they must never alter accounting facts.

Initial account model:
- MTN MoMo Wallet 1
- MTN MoMo Wallet 2 (a distinct account, even though both wallets share one phone)
- Physical Cash
- Telecel Cash may exist as an inactive account, but ingestion is deferred.

The system must disclose incomplete cash coverage rather than presenting it as a complete spending total. Behavioural metadata is optional; a valid transaction must never require a mood, situation, item list or utility score.

## 2. Core product loop

1. Capture or import a financial event.
2. Preserve source evidence and provenance.
3. Parse, validate, deduplicate and resolve the account.
4. Post a balanced ledger transaction only when the event is sufficiently certain.
5. Route ambiguous events to a review queue.
6. Group transactions into purchases and optionally enrich items.
7. Build evidence-backed behavioural profiles and insights (future milestone).
8. Evaluate recommendations against later outcomes and user feedback (future milestone).

### Terminology: “acquisition pipeline”

In this project, **acquisition** means acquisition of financial transaction data into the system. It does not mean customer acquisition or a marketing funnel.

The implemented M2 pipeline is:
`source adapter → filter → protect payload → fingerprint/deduplicate → parser → validate → resolve wallet → classify event → post or review`.

It supports an OS-neutral adapter contract, a synthetic MTN fixture parser, two-layer duplicate detection, a review queue and idempotent manual cash entry. Production SMS inbox capture is not implemented.

## 3. Product and data principles

- Accounting correctness before intelligence.
- Integer minor units only; no floating-point money.
- Every owner-scoped record is protected by RLS.
- Posted transactions and journal entries are immutable; corrections use reversals.
- Transfers between owned accounts are neither income nor expenditure.
- Fees are separate expense components.
- Pending, ambiguous, failed and balance-notification events do not become posted expenditure/income.
- Purchase totals, ledger-confirmed expenditure and funding allocations remain distinct and reconciled, never collapsed or double-counted.
- Accounting category, nutritional class and behavioural function are separate classification dimensions.
- AI inferences must carry evidence, confidence, observation count and time window. They are not user-confirmed facts unless explicitly confirmed.
- Prompt versions are immutable and rollbackable; AI must never rewrite accounting rules.
- Insufficient or incomplete data must produce an explicit limitation, not false precision.

## 4. Architecture and implementation

### Current stack

- PostgreSQL relational store and versioned SQL migrations.
- Python 3.12 implementation with psycopg 3.
- Thin service modules under `app/`: ledger, ingestion and purchases.
- pytest acceptance suite against a fresh throwaway PostgreSQL database.
- No ORM, frontend, API service, production authentication provider or cloud deployment has been added.

### Implemented domains

**M1 — Accounting foundation**
- Owner-scoped accounts, ledger accounts, transactions and journal entries.
- Controlled posting, transfer and reversal operations.
- Database-level deferred constraint trigger rejects unbalanced posted transactions even when application code is bypassed.
- RLS fails closed without an owner context.
- Integer-pesewa balances derived from journal entries.

**M2 — Transaction-data acquisition**
- OS-neutral source adapter interface.
- Synthetic MTN MoMo parser `mtn_sms_v0`.
- Source-message and parser-run provenance.
- Duplicate protection by content fingerprint and provider reference.
- Review queue for unknown or ambiguous events.
- Idempotent manual cash transaction service.
- No production SMS capture; parser grammar is synthetic.

**M3 — Purchases and behavioural observations**
- Purchase lifecycle and purchase items.
- Funding allocations linked to posted expense transactions.
- Database-level funding capacity, eligibility, currency and item-total safeguards.
- Cash purchase flow reuses the M2 manual cash service atomically.
- Purchase/ledger reconciliation views.
- Independent accounting, nutritional and behavioural-function classifications with provenance.
- Optional behavioural observations; accounting does not depend on them.

### Evidence

| Milestone | Evidence | Status |
|---|---|---|
| M1 | 23 tests passed on a fresh PostgreSQL database; migration/rollback and direct SQL rejection of unbalanced posting verified | Merged |
| M2 | 41 tests passed; synthetic ingestion, idempotency, review and manual cash flows verified; fresh-clone evidence preserved | Merged |
| M3 | 106 tests passed on a clean clone of merged `main`; migrations 001–003 fresh-applied, idempotently re-run and rollback round-trip verified | Merged |

Primary M3 evidence: [`milestone3_main_106_passed.log`](evidence/milestone3_main_106_passed.log).  
Implementation record: [`IMPLEMENTATION_STATUS.md`](../IMPLEMENTATION_STATUS.md).  
Decision record: [`DECISIONS.md`](DECISIONS.md).

## 5. Current roadmap and authority

| Milestone | Scope | State |
|---|---|---|
| M0 | Repository/environment reconnaissance | Complete |
| M1 | PostgreSQL accounting foundation | Complete and merged |
| M2 | Transaction-data acquisition foundation | Complete and merged |
| M3 | Purchase and behavioural data model | Complete and merged |
| M4 | Intelligence foundation: profiles, snapshots, insight lifecycle, evaluation and prompt versioning | Not started; queued |
| M5 | Reporting: account/transaction views, weekly analysis, completeness and trends | Not started; queued |
| M6 | Usable Windows desktop application | **Next authorised implementation target** |
| M7 | Android Studio application over the same financial system | Later, after desktop works with real data |

The owner confirmed the delivery order: **Windows desktop first → test with real personal financial activity → Android application later**. This direction is recorded in PR #7 and GitHub Issue [#8](https://github.com/ddelaraiye/personal-finance-intelligence/issues/8).

M6 is deliberately a working application milestone, not another architecture-review cycle. Its first vertical slice must include:
1. Repeatable first-run database bootstrap and owner/account seeding.
2. Account overview with separate MTN wallets and physical cash.
3. Transaction history.
4. Manual income, expense and transfer entry.
5. Purchase/item workflow using M3 services.
6. Basic reconciliation visibility without double counting.

M6 excludes Android implementation, production SMS permissions, cloud hosting, multi-user commercial onboarding, AI/adaptive prompts, forecasting/ML, weekly reports and Financial Wrapped.

## 6. M6 implementation constraints

- Start from the current `main` HEAD and verify it before work.
- Reuse `app.ledger`, `app.ingestion` and `app.purchases`; do not rewrite the ledger or purchase engine.
- Add a thin UI-facing application interface/facade. The UI must not issue SQL.
- Keep that boundary transport-neutral for the later Android client.
- Do not expose PostgreSQL directly to a phone client.
- Choose the simplest maintainable Windows-compatible UI and packaging approach that fits the existing Python stack; record the choice.
- First-run setup must not overwrite an existing financial database or duplicate the owner/accounts.
- Include backup/recovery guidance before destructive operations.
- Preserve every M1–M3 invariant and keep the existing 106-test suite green.
- Deliver a reproducible Windows build/package or documented build command, setup instructions, screenshots/walkthrough and test/build logs.
- Publish through a GitHub feature branch and PR. Local-only work is not delivery.

## 7. Open questions and explicit non-assumptions

These are not permission to block unrelated M6 work:
- Phone operating system and actual MTN SMS formats remain unverified.
- Two MTN wallets share one phone; wallet identity must be resolved from verified message structure or explicit mapping. Ambiguity goes to review.
- Production capture mechanism (Android SMS, import/export or other supported adapter) remains open.
- Production hosting and authentication provider remain open.
- AI provider/model and operating-cost limits remain open.
- No live parser correctness claim can be made from synthetic fixtures.

## 8. Source-of-truth map

- Product requirements: [`docs/spec/PRODUCT_SPEC.md`](spec/PRODUCT_SPEC.md)
- Canonical data model: [`docs/spec/DATA_MODEL.md`](spec/DATA_MODEL.md)
- Ledger invariants: [`docs/spec/ACCOUNTING_RULES.md`](spec/ACCOUNTING_RULES.md)
- Transaction acquisition: [`docs/spec/INGESTION_SPEC.md`](spec/INGESTION_SPEC.md)
- Behavioural intelligence: [`docs/spec/BEHAVIORAL_INTELLIGENCE.md`](spec/BEHAVIORAL_INTELLIGENCE.md)
- Acceptance tests: [`docs/spec/ACCEPTANCE_TESTS.md`](spec/ACCEPTANCE_TESTS.md)
- Original implementation sequence: [`docs/spec/IMPLEMENTATION_PLAN.md`](spec/IMPLEMENTATION_PLAN.md)
- Actual implementation decisions: [`docs/DECISIONS.md`](DECISIONS.md)
- Current execution record: [`IMPLEMENTATION_STATUS.md`](../IMPLEMENTATION_STATUS.md)
- Current authorised work: [GitHub Issue #8](https://github.com/ddelaraiye/personal-finance-intelligence/issues/8)
- PR #6 (M3 implementation): [merged](https://github.com/ddelaraiye/personal-finance-intelligence/pull/6)
- PR #7 (M3 post-merge verification and delivery path): [merged](https://github.com/ddelaraiye/personal-finance-intelligence/pull/7)

## 9. Evidence hierarchy

When sources disagree:
1. Current owner-approved decisions and the current authorised GitHub issue govern what may be done next.
2. The current code, migrations and executable tests establish what is implemented.
3. `IMPLEMENTATION_STATUS.md` and in-repository evidence logs establish what has actually been run and published.
4. `docs/DECISIONS.md` explains implementation deviations and accepted limitations.
5. `docs/spec/` defines product requirements and intended future capabilities; a specification is not proof of implementation.

Never upgrade a proposed, planned or locally tested feature into a merged/delivered feature without repository and evidence verification.
