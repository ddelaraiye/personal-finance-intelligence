# Accounting Rules and Ledger Invariants

## 1. Fundamental rule

The ledger is the financial source of truth. A transaction is an event; journal entries express its financial effect. UI totals must be derived from posted journal entries, not independently maintained mutable balance fields.

## 2. Debit/credit convention

Use standard double-entry accounting:
- Asset increases: debit
- Asset decreases: credit
- Expense increases: debit
- Income increases: credit
- Liability increases: credit
- Equity increases: credit

Every posted transaction must have at least two journal entries and total debits equal total credits in the same currency.

## 3. Illustrative postings

### A. Food purchase of GH₵25.50 from MTN wallet 1
- Debit Food Expense: 2,550 pesewas
- Credit MTN Wallet 1 asset: 2,550 pesewas

### B. Receive GH₵500 allowance
- Debit relevant wallet asset: 50,000
- Credit Allowance/Income account: 50,000

Do not assume every inflow is income. Loans, refunds, transfers and reimbursements require distinct event classification.

### C. Transfer GH₵100 from MTN wallet 1 to MTN wallet 2
- Debit MTN Wallet 2 asset: 10,000
- Credit MTN Wallet 1 asset: 10,000

No expense or income is created.

### D. Withdraw GH₵100 cash with GH₵1 fee
- Debit Cash asset: 10,000
- Debit Withdrawal Fee expense: 100
- Credit MTN Wallet 1 asset: 10,100

The withdrawal itself is not expenditure. The fee is expenditure.

### E. Reversal
Create a new transaction linked to the original, with opposite postings. Never erase the original posted transaction.

## 4. Transaction lifecycle

Suggested states:
- `draft`
- `pending`
- `needs_review`
- `posted`
- `reversed`
- `void`

Only `posted` entries affect confirmed ledger balances. `reversed` refers to an original event that has been compensated by a linked reversal; the original remains auditable.

Failed messages should not create posted financial entries.

## 5. Posting invariants

1. Debits and credits are positive integers.
2. A journal row has exactly one of debit or credit greater than zero.
3. All lines in a transaction share currency.
4. Posted transaction must balance.
5. A posted journal entry cannot be edited or deleted through normal application paths.
6. Correction is reversal plus replacement.
7. Each ledger account belongs to one owner.
8. Transactions cannot post to another owner's ledger account.
9. No floating-point arithmetic for money.
10. Transfers are not income/expense.
11. Fees are separate expense postings.
12. Pending/unclassified SMS do not affect balances.

## 6. Reconciliation

Store, where available:
- provider-reported balance
- calculated ledger balance
- balance observation time
- difference
- reconciliation status

A balance SMS is a balance observation, not automatically a transaction. Reconciliation differences should create a review task, not an invented adjustment.

## 7. Duplicate policy

Prefer provider transaction reference scoped to provider/account when stable and unique. Otherwise use a composite fingerprint and flag ambiguous near-duplicates. Never merge two legitimate transactions solely because amount and timestamp are similar.

## 8. Required database enforcement

Use a controlled posting function and a deferred constraint trigger (or equivalent robust database-level mechanism) to ensure the sum of journal lines balances when a transaction is posted. A row-level CHECK constraint cannot enforce aggregate balance across journal rows.

The application must not be the only layer enforcing ledger invariants.
