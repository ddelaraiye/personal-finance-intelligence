# M3 Deliverable 4 — Risk Assessment

Grading: severity S1 (critical) / S2 (major) / S3 (minor); likelihood H / M / L for the initial single-user deployment. Every S1/S2 risk has a designed mitigation (Deliverable 2) and a pinning acceptance test (Deliverable 5).

## 1. Double-counting risks

| Risk | Sev. | Lik. | Mitigation | Residual |
|---|---|---|---|---|
| R1 transaction over-allocated across purchases | S1 | M | trigger capacity check vs allocatable; partial unique index; AT-048 | direct-SQL writes as table owner bypass RLS; triggers validate touched rows only — acceptable single-user, noted in DECISIONS |
| R2 transfer / fee / withdrawal funds a purchase | S1 | M | expense-only type whitelist in the guard; allocatable = 0 shown for non-allocatable types; AT-049 | none known |
| R3 fee inside a payment funded as purchase | S2 | H (MoMo fees common) | `is_fee_account` excludes fee debits from capacity (D-M3-05); scenario S2 pinned | unflagged owner-defined fee accounts (documented limitation) |
| R4 reversed funding transaction keeps counting | S1 | L | reversal blocked while active allocations exist (D-M3-10); voiding explicit; AT-049 | reversal becomes a two-step procedure |
| R5 purchase total counted at item and purchase level | S2 | M | attribution rule partitions total into items + residual exactly once | mislabelled items shift categories, never totals |
| R6 cash spending double-counted after reconciliation | S2 | M | reconciliation voids the account-only allocation first; exactly-one CHECK forbids coexistence | none known |

## 2. Data integrity risks

| Risk | Sev. | Lik. | Mitigation | Residual |
|---|---|---|---|---|
| R7 cross-owner references | S1 | L | composite same-owner FKs on every new link + RLS; AT-004-style isolation retested | none known |
| R8 currency mismatch purchase↔funding | S2 | L | guard requires equal currencies on both paths; GHS-only today | multi-currency deferred by design |
| R9 funding-basis ambiguity when total is NULL | S2 | M | basis = COALESCE(total, item sum); neither → cannot be funded (loud error) | unknown-total purchases stay unfundable until completed |
| R10 orphans after purchase changes | S3 | L | ON DELETE RESTRICT everywhere; cancellation over deletion; hard delete only with no children | none known |
| R11 migration breaks M1/M2 | S1 | L | additive migration except unused `purchase_funding` evolution; fresh apply + idempotency + rollback round trip + 41-test regression as exit criteria | none known |

## 3. Ambiguous funding scenarios (explicit policy, not silence)

- **Mixed cash + MoMo funding**: representable — two allocations on one purchase (one account-only, one transaction-funded); the exactly-one rule applies per row.
- **Refunds of a purchase**: deferred (assumption A4). The ledger already handles refund transactions; a purchase-layer refund policy (does the purchase become partially unfunded? does utility history change?) needs product thought and is recorded as deferred scope.
- **Shared / social spending**: no first-class representation in M3; captured as a note or behavioural observation, with the Social behavioural function keeping such purchases visible. If needed later, allocation-per-shareholder is an additive extension.

## 4. Classification and behavioural data quality

- **R12 label sprawl**: per-owner unique names + seeds keep the catalog small; labels in use cannot be deleted (ON DELETE RESTRICT); renames are the correction path.
- **R13 multi-label ambiguity**: mixed meals carry several nutritional labels treated as co-equal; composition weights deferred (D-M3-14) — limits nutritional precision, not financial accuracy.
- **R14 behavioural sparsity and recall bias**: enrichment is optional and will be sparse; the system discloses coverage rather than inferring; `assigned_by` / `confirmed_by_user` keep system suggestions distinct from user-confirmed facts (intelligence layer requirement).
- **R15 purchase-level vs item-level category conflict**: precedence fixed by the attribution rule; conflicts change detail, never totals.

## 5. Migration and backward compatibility

Migration surface: one new table; ALTERs on `purchase_records` (unused), `purchase_funding` (unused, shape change required for cash funding) and `ledger_accounts` (additive flag, approval-flagged); one seed function; three triggers; three views. Verification protocol unchanged from M1/M2:

1. clean apply to a fresh database; 2. idempotent re-run; 3. drop-and-reapply rollback round trip (`.down` restores the original `purchase_funding` composite PK); 4. full regression (M1 23 + M2 18 + M3 additions) on a fresh clone of merged `main`; 5. execution log preserved in-repo under `docs/evidence/`.
