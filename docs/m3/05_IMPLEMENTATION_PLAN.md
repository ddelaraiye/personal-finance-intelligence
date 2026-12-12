# M3 Deliverable 5 — M3 Implementation Plan (not implemented)

A sequence of six small, independently testable stages, each ending in a mergeable state. **Nothing below has been implemented; no test has been run.** Test counts are targets derived from the acceptance catalog; the actual suite size is whatever the implemented stages produce, recorded with evidence in-repo as in M1/M2. Each stage follows the established workflow: feature branch → PR review → fresh-clone verification before merge.

## 1. Stage sequence

| Stage | Content | Files | Exit criteria |
|---|---|---|---|
| 1. Schema evolution | Migration 003: `purchase_records` columns; `purchase_funding` evolution; `purchase_classifications`; `is_fee_account`; seed function; `.down` script | `db/migrations/003_purchase_domain.sql` (+ `.down`), seed script update | clean fresh-database apply; idempotent re-run; rollback round trip; 41 regression tests still green |
| 2. Funding integrity | Allocation guard, reversal block, purchase-total guard triggers; capacity SQL | migration 003 (or 004 if review prefers a split) | database-level rejection tests for every guard rule; nothing enforceable only in Python |
| 3. Views | `purchase_funding_status`, `transaction_allocation_status`, `purchase_expenditure_attribution` (security_invoker, fail-closed) | migration 003/004 | view contracts correct for the worked scenarios; unset owner context yields no rows |
| 4. Service layer | `app/purchases`: PurchaseService, classification and observation services over the RLS path | `app/purchases/*.py` | AT-040..AT-046 pass through the application path; incomplete purchases, multi-label items, optional enrichment demonstrated |
| 5. Cash purchases + reconciliation | account-only allocations; link-to-manual-transaction flow (void + re-allocate); FundingService helpers | `app/purchases/funding.py` | AT-047 passes; unreconciled allocations visible |
| 6. Funding relationships + regression | one-to-many and many-to-one funding; exclusion rules; full suite | `tests/test_purchases.py`, `tests/test_funding.py` | AT-048, AT-049 pass; combined suite green on a fresh clone of merged `main`; evidence log committed in-repo |

## 2. Acceptance test catalog (AT-040..AT-049)

AT-040..AT-046 are the engineering package's Milestone 3 exit criteria, adopted verbatim in meaning; AT-047..AT-049 extend the catalogue for funding semantics the package did not anticipate.

| AT | Requirement under test | Stage |
|---|---|---|
| AT-040 | One purchase can contain multiple items | 4 |
| AT-041 | One purchase can be funded by multiple financial transactions | 6 |
| AT-042 | A purchase can be accounted for without behavioural metadata | 4 |
| AT-043 | An item can have multiple nutritional and multiple behavioural-function labels | 4 |
| AT-044 | Accounting category, nutritional class and behavioural function remain distinct dimensions | 4 |
| AT-045 | Expected and actual consumption duration are recorded independently | 4 |
| AT-046 | Utility score, when present, is constrained to 1–5 | 4 |
| AT-047 (new) | A cash purchase without an ingested transaction is funded by an account-only allocation, is flagged unreconciled, and reconciles cleanly to a later manual cash transaction (void + re-allocate); no ledger event is fabricated | 5 |
| AT-048 (new) | One posted expense funds two purchases exactly within allocatable capacity; over-allocation rejected by the database; unallocated remainder visible; purchase total cannot drop below the funded amount | 2, 6 |
| AT-049 (new) | Transfer, fee, withdrawal and reversed transactions cannot fund purchases; a funded transaction cannot be reversed until its allocations are voided; purchase expenditure excludes transfers and counts fees once | 2, 6 |

## 3. Milestone exit criteria

- All AT-040..AT-049 acceptance tests pass, plus migration and trigger-level database tests, on a fresh throwaway database.
- Combined regression (M1 + M2 + M3) passes 100% from a fresh clone of merged `main` on PostgreSQL 18.6, with the execution log preserved in-repo under `docs/evidence/` (M1/M2 pattern).
- Migration 003 applies cleanly and idempotently; its rollback restores the pre-M3 shape (round trip verified).
- `docs/DECISIONS.md` gains D-M3 entries mirroring the decision register (D21 onwards); `IMPLEMENTATION_STATUS.md` records the milestone with the same evidence discipline as M1 and M2.
- No change to posted-transaction immutability, balance enforcement, RLS policies or the ingestion pipeline; the 41 existing tests pass unmodified.

## 4. Deliberately not started

Per the assignment, implementation has not begun. This plan is the pre-implementation deliverable; the next action after approval of the flagged decisions (D-M3-01, 03, 04, 05, 10, 14) is Stage 1 only.
