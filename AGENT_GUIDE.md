# Agent Guide — Personal Finance Intelligence

This file is the entry point for any agent continuing this repository. Read it before planning or editing.

## Read order

1. `README.md` — repository map and local quickstart.
2. `docs/PROJECT_HANDOFF.md` — product intent, verified implementation state, constraints and next authorised work.
3. `IMPLEMENTATION_STATUS.md` — latest milestone record and evidence references.
4. `docs/DECISIONS.md` — implementation decisions D1–D32 and known limitations.
5. `docs/spec/README.md`, then the relevant source specifications:
   - `PRODUCT_SPEC.md`
   - `DATA_MODEL.md`
   - `ACCOUNTING_RULES.md`
   - `INGESTION_SPEC.md`
   - `BEHAVIORAL_INTELLIGENCE.md`
   - `ACCEPTANCE_TESTS.md`
   - `IMPLEMENTATION_PLAN.md`
6. The current authorised task: GitHub Issue [#8 — M6 Windows desktop application](https://github.com/ddelaraiye/personal-finance-intelligence/issues/8).
7. Inspect the actual current `main` HEAD, working tree, migrations, services and tests before changing anything.

## Current verified baseline (2026-12-13)

- Repository: `ddelaraiye/personal-finance-intelligence`.
- `main`: `3f9b939f43dc4ae6e47421963f67672a6549b8f3`.
- M1 accounting foundation: merged.
- M2 transaction-data acquisition foundation: merged.
- M3 purchase and behavioural data model: PR #6 merged at `e136592c340e9488dacffe6adc04f8999ef3b456`.
- PR #7 merged the M3 post-merge verification record and desktop-first/Android-next delivery direction at `3f9b939f43dc4ae6e47421963f67672a6549b8f3`.
- Fresh-clone post-merge verification: migrations 001–003 applied, idempotency and rollback round trip passed, full suite **106 passed**. See `docs/evidence/milestone3_main_106_passed.log`.
- M6 issue #8 is open and is the next authorised implementation target.
- No desktop UI, Android app, production SMS capture, intelligence engine, weekly reporting or Financial Wrapped has been implemented.

## Execution rules

- **Do not restart architecture discovery.** The product direction and backend foundations are established. Inspect, reuse and implement the authorised vertical slice.
- **Next target is M6 Windows desktop.** Deliver a usable Windows PC application over the existing PostgreSQL backend and `app.*` services. Test with real personal financial activity only after safe setup and owner-controlled data entry.
- **Android is later.** The Android Studio client follows a working, tested desktop application. Do not start Android work in M6.
- M4 intelligence and M5 reporting remain queued. Do not silently add them to M6.
- Keep UI code free of SQL and accounting rules. Use a thin application-facing facade over existing services.
- Preserve integer-pesewa arithmetic, double-entry, RLS owner isolation, immutable posted facts, reversals, transfer semantics, idempotency and purchase-funding integrity.
- Bootstrap must be repeatable and must not create duplicate owners/accounts or overwrite an existing financial database. Back up before any destructive database operation.
- Keep the client-facing boundary transport-neutral. A future Android client must not connect directly to PostgreSQL.
- No production SMS permissions or live capture until the device OS, platform policy and real message formats are verified. Synthetic parser fixtures are not evidence of production parser correctness.
- No credentials, real SMS payloads, phone numbers or personal financial data in Git.
- Do not introduce paid services, cloud deployment, ML, Kubernetes, microservices or a new ORM without a demonstrated requirement and owner approval.
- Work on a feature branch, keep the application runnable, run the full suite, add focused tests, publish the branch and open a PR against `main`. Local-only work is not delivery.
- Escalate only material product-behaviour decisions or significant financial-integrity/security risks. Make routine implementation decisions autonomously.

## Required completion report

Record: starting commit and branch; files changed; implementation decisions; exact commands; test/build results; Windows launch/package evidence; screenshots or walkthrough; database safety checks; known limitations; PR URL; and the next concrete task. Never claim an unexecuted test or unbuilt package passed.
