# Acceptance Tests

The engineering agent must implement automated tests for these cases. Test names may differ, but the behaviour must be demonstrated.

## A. Accounts and ownership

- AT-001: Create two MTN wallets for one owner; IDs and balances remain distinct.
- AT-002: Create physical cash account.
- AT-003: Telecel account can exist as inactive without ingestion enabled.
- AT-004: A user cannot read or write another owner's account or transaction.
- AT-005: A financial account maps to a valid asset ledger account owned by the same user.

## B. Ledger

- AT-010: Post a GHS 25.50 expense from MTN wallet 1; debit expense and credit wallet by 2,550 minor units.
- AT-011: Receive GHS 500; wallet asset increases and correct inflow account is credited.
- AT-012: Transfer GHS 100 between own MTN wallets; source decreases, destination increases, expense/income totals unchanged.
- AT-013: Withdraw GHS 100 with GHS 1 fee; cash increases by 10,000, wallet decreases by 10,100, fee expense increases by 100.
- AT-014: An unbalanced posted transaction is rejected by the database.
- AT-015: A journal row with both debit and credit populated is rejected.
- AT-016: A journal row with neither debit nor credit populated is rejected.
- AT-017: Posted journal entries cannot be silently edited/deleted through normal application operations.
- AT-018: Reversal creates compensating entries and preserves original transaction.
- AT-019: Pending/failed transactions do not affect confirmed balances.
- AT-020: Money uses integer minor units; no float rounding drift.

## C. Ingestion

- AT-030: Same source message imported twice creates one source event/financial transaction.
- AT-031: Different accounts can produce same amount and similar timestamps without being merged automatically.
- AT-032: Unknown message becomes review item and creates no ledger posting.
- AT-033: Balance notification is not treated as income.
- AT-034: Fee component is posted separately from principal.
- AT-035: Parser output stores parser version and confidence.
- AT-036: Unresolved wallet identity enters review queue.
- AT-037: Reversal message links to original where resolvable; otherwise review.
- AT-038: OTP-like and unrelated messages are excluded from transaction ingestion.

## D. Purchase and behaviour

- AT-040: One purchase can contain multiple items.
- AT-041: One purchase can be funded by multiple financial transactions.
- AT-042: A purchase can be accounted for without behavioural metadata.
- AT-043: An item can have multiple nutritional labels and multiple behavioural-function labels.
- AT-044: Accounting category, nutritional class and behavioural function remain distinct.
- AT-045: Expected duration and actual duration can be recorded independently.
- AT-046: Utility score, when present, is constrained to 1–5.

## E. Intelligence and adaptation

- AT-050: Analysis period stores the prompt version used.
- AT-051: Profile snapshot preserves historical profile state.
- AT-052: Inferred profile fields include confidence/evidence metadata.
- AT-053: Insight stores target metric, expected direction and baseline.
- AT-054: Evaluation records outcome window and context.
- AT-055: Prompt configuration change creates a new version or immutable revision.
- AT-056: Prior prompt version can be restored.
- AT-057: AI-generated inference is not stored as user-confirmed fact without confirmation.
- AT-058: Insufficient or incomplete data produces an explicit limitation rather than a false conclusion.

## F. Reporting

- AT-060: Internal transfers are excluded from income and expenditure totals.
- AT-061: Fees are included in expenditure.
- AT-062: Reversed entries are handled correctly in net totals.
- AT-063: Report shows coverage/completeness and unclassified transaction count.
- AT-064: Cash incompleteness is not presented as a complete spending total.

## Definition of pass

- Automated tests execute in the target environment.
- Test output is saved or included in the agent report.
- No test is marked passed without execution.
- Database-level integrity tests are included, not only application unit tests.
