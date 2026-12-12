# M3 Deliverable 3 — Decision Register

Each entry: decision, alternatives with trade-offs, recommendation, approval flag. **Basis** separates established requirements (assignment / engineering package / verified repository state) from assumptions (A1–A4 in the review document) and new recommendations. Six decisions require explicit approval: D-M3-01, D-M3-03, D-M3-04, D-M3-05, D-M3-10, D-M3-14.

---

## D-M3-01 — Purchases are independent entities joined to transactions by an allocation table

- **Decision**: evolve the existing `purchase_records` / `purchase_funding` pair; allocations are the only counting unit.
- **Basis**: recommendation, consistent with the established package data model ("a purchase may be funded by multiple transactions").
- **Alternatives**: (1) embed purchase context in transaction metadata — rejected: posted metadata is immutable (M1 guard, M2 provenance discovery), one transaction may map to several purchases or none, cash purchases have no transaction; (2) purchases as shadow ledger accounts — rejected: purchases are analytical, not financial facts; per-purchase ledger accounts would distort the chart of accounts and force balanced postings for non-financial events; (3) generic bidirectional linkage — rejected as unnecessary symmetry.
- **Trade-offs**: one extra join per expenditure query and one enforcement surface; in exchange, double counting is a constraint problem and many-to-many funding is natural.
- **Recommendation**: adopt. Smallest robust structure satisfying all funding scenarios; reuses existing tables.
- **Approval required**: **Yes** (directional; fixes the funding contract).

## D-M3-02 — Incomplete purchases: total known, items unknown or partial

- **Decision**: keep `total_minor` nullable, items optional; no pseudo-item for the unspecified remainder; residual computed at query time.
- **Basis**: established (package permits nullable totals and optional items; assignment requires incomplete purchase support).
- **Alternatives**: explicit "Unspecified" placeholder item (pollutes item lists, double-counts if forgotten); require itemisation before counting (violates low-friction capture); stored `items_subtotal` column (derivable, drift-prone).
- **Trade-offs**: small aggregate per purchase in the attribution view; negligible at personal scale. Item sums exceeding the total are rejected (loud errors, no drift).
- **Recommendation**: adopt.
- **Approval required**: no.

## D-M3-03 — Cash spending: purchase + account-only allocation, optionally reconciled

- **Decision**: an allocation references exactly one of a posted expense transaction or a financial account; cash purchases reconcile later to a manual cash-outflow transaction by voiding the account-only allocation and allocating against the transaction.
- **Basis**: recommendation implementing the established requirement that cash purchases without automatically captured transactions be representable.
- **Alternatives**: purchase without funding rows for cash (cash expenditure silently lost; partial cash+MoMo unrepresentable); auto-synthesise a ledger cash-outflow per cash purchase (fabricates posted financial events, duplicates M2's dedup problem, contradicts explicit-intent manual service); account-only allocations without reconciliation (gap invisible).
- **Trade-offs**: a window exists in which the purchase layer counts expenditure the ledger has not yet recorded; the funding status view discloses it as `unreconciled` rather than hiding it (spec principle 4). Reconciliation is void-plus-reallocate, keeping history auditable.
- **Recommendation**: adopt; the M2 manual cash service is the reconciliation target; no new ledger-writing path.
- **Approval required**: **Yes** (relaxes the funding FK contract).

## D-M3-04 — Double counting prevented by trigger-enforced allocation invariants

- **Decision**: database-level enforcement: allocations reference only posted, non-reversed, `expense` transactions; one active allocation per (purchase, transaction); per-transaction Σ allocations ≤ allocatable capacity; per-purchase Σ allocations ≤ funding basis.
- **Basis**: recommendation following the established M1 philosophy (the database is the enforcement layer, D3).
- **Alternatives**: service-layer validation only (M1's own history argues against it); deferred constraint triggers (not needed — checks are single-row plus bounded aggregates, ordinary BEFORE triggers fail fast); post-hoc reconciliation job (detection instead of prevention).
- **Trade-offs**: capacity check aggregates per write; trivially cheap with the proposed partial index at personal scale. The `expense`-only whitelist excludes `adjustment`/`other`; extensible with one line plus tests if a real case appears.
- **Recommendation**: adopt.
- **Approval required**: **Yes** (contractual enforcement approach).

## D-M3-05 — Fee-aware allocatable capacity via `ledger_accounts.is_fee_account`

- **Decision**: additive `is_fee_account boolean` (default false); true for seeded fee accounts 5500/5510; allocatable capacity = transaction amount − journal debits on fee-flagged accounts.
- **Basis**: new recommendation; motivated by established M2 facts (fee components are separate journal lines; header amount includes fees per D4).
- **Alternatives**: hard-code fee account codes in the trigger (taxonomy buried in procedural code, breaks under chart customisation); treat the full header amount as allocatable (every allocated payment-with-fee purchase overstates purchase expenditure by the fee); store `fee_minor` on transactions (duplicate, derivable, on an immutable table).
- **Trade-offs**: one additive column + one UPDATE + one seed-function line; no existing behaviour changes. Residual risk: an owner-defined fee account not flagged — documented limitation.
- **Recommendation**: adopt. Without it, scenario S2 double-counts the fee.
- **Approval required**: **Yes** (only proposed touch on an M1 table).

## D-M3-06 — Partial funding and unallocated amounts are computed, visible states

- **Decision**: remaining funding, unallocated transaction capacity and unreconciled cash allocations are derived by views; nothing stored, nothing hidden.
- **Basis**: recommendation implementing the disclosure principle (no false precision; AT-064).
- **Alternatives**: stored remaining-amount columns (derivable, drift-prone); blocking partially-funded purchases from analysis (visibility, not exclusion, is the answer); auto-creating compensating allocations (fabricates attribution).
- **Trade-offs**: reports join views rather than reading columns — the same derived-balances philosophy the ledger already uses.
- **Recommendation**: adopt.
- **Approval required**: no.

## D-M3-07 — Classification catalog: user-owned with system seeds

- **Decision**: keep `classification_labels` owner-scoped with per-owner unique names; seed each new owner with defaults across the three dimensions.
- **Basis**: established schema direction; seeds are a new, low-risk addition.
- **Alternatives**: global shared catalog (identical in effect for one user; adds a cross-owner read path RLS forbids); fixed enums (personal vocabulary; heavy migrations); free text (label sprawl).
- **Trade-offs**: seeds must be inserted per owner (one idempotent function, mirrors `seed_default_categories`). Seeds carry `is_system = true` but stay editable.
- **Recommendation**: adopt; accounting seeds mirror the default chart; nutritional seeds mirror the package's classes; behavioural seeds mirror the six functions named in the assignment (Stabilizer, Convenience, Leak Risk, Buffer, Performance, Social), user-extensible.
- **Approval required**: no.

## D-M3-08 — Classification storage and versioning

- **Decision**: keep assignment rows with `assigned_by`, `confidence`, `confirmed_by_user`; re-classification replaces rows through the service; full temporal version history deferred.
- **Basis**: established schema design; the deferral is a recommendation.
- **Alternatives**: mutable rows with `updated_at` (silently discards the previous label); append-only assignments with `superseded_at` (more faithful history, no demonstrated need, heavier queries); jsonb history documents (premature infrastructure).
- **Trade-offs**: replace-on-relabel cannot answer "what was this labelled before"; an append-only upgrade later is additive and cheap. `confirmed_by_user` already preserves the fact-level distinction the intelligence layer requires (AT-057 principle).
- **Recommendation**: adopt; revisit versioning only with a concrete consumer.
- **Approval required**: no.

## D-M3-09 — Behavioural field placement: purchase-level vs item-level

- **Decision**: purchase-level observations: situation, state, planned/unplanned, utility, regret, solved-future-problem. Item-level: expected and actual consumption duration. Retain the single `behavior_observations` table with exactly-one target.
- **Basis**: established schema pattern; the placement convention formalised as a recommendation.
- **Alternatives**: denormalise onto purchases/items (burdens every capture; contradicts the shipped design); split into two tables (the existing CHECK already expresses the union); duration also at purchase level (allowed for single-item purchases; documented convention, not a constraint).
- **Trade-offs**: one join per analysis; the intelligence layer pays it anyway when reading evidence.
- **Recommendation**: adopt; no schema change needed.
- **Approval required**: no.

## D-M3-10 — Editing a purchase after its funding transaction has been posted

- **Decision**: descriptive fields and items stay editable; total cannot drop below the active funded amount; a funding transaction cannot be reversed while active allocations exist; cancellation requires voided allocations; no hard delete while children exist.
- **Basis**: recommendation answering decision question 9.
- **Alternatives**: auto-void allocations on reversal (silent mutation of purchase facts — rejected); allow reversal with dangling allocations (counts reversed money — the worst double counting; rejected); lock purchases once funded (blocks the normal enrich-after-fund lifecycle — rejected).
- **Trade-offs**: reversal becomes two steps (void, then reverse) with clear errors naming affected purchases; FundingService provides list-and-void helpers so it is one intentional act.
- **Recommendation**: adopt. Every edit path either cannot affect financial truth or is forced through an explicit, visible step.
- **Approval required**: **Yes** (reversal-blocking changes operational workflow).

## D-M3-11 — Purchase lifecycle: active / cancelled, no draft state

- **Decision**: `status in ('active','cancelled')`; cancelled purchases keep rows and are excluded from views; hard delete only while a purchase has no children.
- **Basis**: recommendation; deliberately minimal.
- **Alternatives**: a draft state (duplicates incompleteness semantics); no status with hard delete everywhere (cascade-deleting a purchase referenced by a later intelligence snapshot corrupts evidence chains); versioned lifecycle (premature).
- **Recommendation**: adopt.
- **Approval required**: no.

## D-M3-12 — Purchase-level classification via a new `purchase_classifications` table

- **Decision**: mirror `item_classifications` at purchase level; attribution gives the purchase-level accounting label precedence only over the residual and non-itemised totals.
- **Basis**: recommendation closing gap G4; required by the established incomplete-purchase requirement.
- **Alternatives**: generalise `item_classifications` with a nullable item id (recreates target ambiguity); reuse `transaction_categories` (its semantics — income, fee, transfer — do not match purchase dimensions); no purchase-level classification (non-itemised purchases collapse into uncategorised).
- **Trade-offs**: one more table and one precedence rule; category expenditure becomes complete for any itemisation state. Dimension scope at purchase level is service-validated (accounting expected; nutritional discouraged but not blocked — avoiding a cross-table CHECK).
- **Recommendation**: adopt.
- **Approval required**: **Yes** (new table; recommended, flagged for confirmation).

## D-M3-13 — `transaction_categories` vs the accounting dimension of `classification_labels`

- **Decision**: keep the two taxonomies separate in M3; the purchase layer's accounting dimension is the classification home for expenses (D20 leaves ingested postings uncategorised); any mapping deferred until a concrete reporting need exists.
- **Basis**: established direction (D20) plus recommendation on the deferral.
- **Alternatives**: merge catalogs (ledger categories type non-purchase transactions; semantics mismatch); derive purchase labels from ledger categories (nothing to derive from — ingested postings carry no category); sync job (machinery without a consumer).
- **Trade-offs**: two small taxonomies coexist; seeds are name-aligned so a future mapping is trivial.
- **Recommendation**: adopt and record; revisit when M5 reporting defines a requirement.
- **Approval required**: no.

## D-M3-14 — M3 scope boundary: what is deliberately left for later

- **Decision**: M3 delivers the purchase domain model, funding integrity, classification and optional behavioural capture with views and services. Deferred: automatic purchase↔transaction matching and reconciliation; recurring purchase detection; budgets, forecasts, weekly reports; nutritional analysis beyond storage; composition weights for multi-label nutrition; merchant/vendor master data; multi-currency; receipt/OCR capture; consumption reminders.
- **Basis**: recommendation consistent with the "simplest robust model" objective.
- **Alternatives**: a wider M3 including basic weekly reporting (rejected: M5 owns reporting; building report surfaces before the attribution rule survives real usage invites redesign); automatic matching (rejected: capture is manual-first by design; a wrong automatic match is worse than an explicit click).
- **Trade-offs**: early weekly numbers require manual purchase capture discipline; every deferral is an additive feature, not a structural change, so nothing becomes expensive later.
- **Recommendation**: adopt the boundary.
- **Approval required**: **Yes** (product scope decision).
