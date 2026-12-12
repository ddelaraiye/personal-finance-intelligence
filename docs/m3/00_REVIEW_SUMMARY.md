# M3 Review 00 — Summary and Approval Checklist

**Milestone 3 Architecture & Product Decision Review (pre-implementation).**
Deliverable set for review before any M3 implementation work. Baseline: remote `main` @ `75095b7` (PR #4 merge). M1 and M2 are closed; the combined suite passed 41/41 on a fresh clone of merged `main` (PostgreSQL 18.6, evidence logs in `docs/evidence/`).

This directory contains the five required deliverables:

| File | Deliverable |
|---|---|
| [01_REPOSITORY_ASSESSMENT.md](01_REPOSITORY_ASSESSMENT.md) | Deliverable 1 — M1/M2 architecture and the exact components M3 should reuse |
| [02_ARCHITECTURE_PROPOSAL.md](02_ARCHITECTURE_PROPOSAL.md) | Deliverable 2 — ER model, tables, constraints, indexes, service boundaries, data lifecycle, accounting interactions |
| [03_DECISION_REGISTER.md](03_DECISION_REGISTER.md) | Deliverable 3 — decision register with alternatives, trade-offs, recommendations, approval flags |
| [04_RISK_ASSESSMENT.md](04_RISK_ASSESSMENT.md) | Deliverable 4 — double-counting, integrity, funding ambiguity, classification, behavioural quality, migration risks |
| [05_IMPLEMENTATION_PLAN.md](05_IMPLEMENTATION_PLAN.md) | Deliverable 5 — staged plan with acceptance tests AT-040..AT-049 (not implemented) |

## Headline findings

1. **M3 is not greenfield.** Migration 001 already ships a complete, RLS-enabled, schema-only purchase and behavioural layer (`purchase_records`, `purchase_funding`, `purchase_items`, `classification_labels`, `item_classifications`, `behavior_observations`). No code references these tables today (verified). The correct move is to evolve them in migration 003, not to design a competing schema. This honours the standing constraint: do not rewrite working implementation.
2. **The ledger stays untouched.** Purchases are independent entities; they reference transactions through funding allocations; a transaction never learns about the purchases it funded. All purchase-layer operations write zero journal rows.
3. **The allocation is the single unit of expenditure counting.** Per-transaction and per-purchase capacity rules, the expense-only type whitelist, and the exactly-one funding-source rule are enforced by database triggers (the M1 enforcement philosophy), not by application discipline.
4. **Five gaps must be closed** (cash purchases, funding validation, lifecycle/provenance, purchase-level classification, fee-aware capacity) — each has one proposal, one decision entry and one risk entry.
5. **The attribution rule** (how purchase totals become category expenditure, counted exactly once) is elevated from implementation detail to a named, tested view contract.

## Decisions requiring explicit approval before implementation

| Decision | Subject | Why approval is needed |
|---|---|---|
| D-M3-01 | Purchases as independent entities joined via funding allocations | Directional: fixes the funding contract for all later milestones |
| D-M3-03 | Cash spending = purchase + account-only allocation, optionally reconciled to a manual cash transaction | Relaxes the current funding foreign-key contract |
| D-M3-04 | Trigger-enforced allocation invariants (capacity, whitelist, uniqueness) | Contractual enforcement approach |
| D-M3-05 | Additive `ledger_accounts.is_fee_account` flag; allocatable = amount − fee components | Only proposed touch on an M1 table |
| D-M3-10 | Reversal of a funded transaction is blocked until its allocations are voided | Changes operational workflow (two-step reversal) |
| D-M3-14 | M3 scope boundary (deferral list) | Product decision |

All other decisions (D-M3-02, 06, 07, 08, 09, 11, 12, 13) either implement established requirements or extend the existing schema in the direction it already points; D-M3-12 (new `purchase_classifications` table) is recommended and flagged for confirmation in the register.

## Evidence base

- Remote `main` = `75095b7` ("Merge PR #4: Milestone 2 fresh-clone re-verification record (Run D)"); verified via GitHub API and a clean local fresh clone.
- PRs #1–#4 all merged; no unmerged feature branches pending.
- Purchase-layer tables referenced by zero application code (searched `app/`, `tests/`, `scripts/`).
- Engineering package v0.1 re-read in full (imported verbatim in-repo under `docs/spec/`).
- M2 41-test evidence preserved in-repo: `docs/evidence/milestone2_pytest_41_passed.log`, `docs/evidence/milestone2_freshclone_pytest_41_passed.log`.

## Status

- Implementation has **not** started. Next action after approval of the six flagged decisions: Stage 1 only (migration 003), per [05_IMPLEMENTATION_PLAN.md](05_IMPLEMENTATION_PLAN.md).
- This PR is documentation only; it contains no schema, code or test changes.
