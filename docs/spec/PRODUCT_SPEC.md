# Product Specification

## 1. Product definition

A personal financial and behavioural intelligence system that captures financial events with minimal effort, maintains an accurate ledger, interprets spending in context, and evaluates whether its recommendations improve subsequent behaviour.

It is **not merely an expense tracker**. Its long-term differentiator is a personal adaptive intelligence layer that learns which patterns matter, which explanations are useful, and which interventions appear to produce measurable changes.

## 2. Primary user and operating assumptions

- Initial user: one individual.
- Initial deployment: personal use.
- Currency: GHS.
- Monetary storage: integer pesewas.
- Initial financial accounts:
  - MTN MoMo wallet 1 (distinct account)
  - MTN MoMo wallet 2 (distinct account)
  - Physical cash
- Telecel Cash exists but is excluded from initial ingestion due to low usage and being on a second phone.
- The two MTN accounts receive SMS on the same phone. This does not prove that the sender/message content uniquely identifies which wallet generated each message.
- User should not have to journal every purchase in detail.

## 3. Product principles

1. **Accounting correctness before intelligence.**
2. **Low-friction capture:** automatic where permitted; quick manual entry otherwise.
3. **Facts, hypotheses and tested outcomes are distinct.**
4. **No false precision:** incomplete cash logging must be disclosed.
5. **No forced behavioural metadata:** a transaction is valid without situation/state/utility fields.
6. **Explainable calculations:** balances and metrics can be traced to source records.
7. **Reversible adaptation:** prompt configurations are versioned and rollbackable.
8. **Personal-first scope:** avoid premature SaaS complexity.

## 4. Core user workflows

### 4.1 Wallet transaction capture
1. Receive a supported MTN transaction SMS or import a sample/export.
2. Identify source provider and candidate wallet.
3. Parse transaction details.
4. Validate required fields and confidence.
5. Detect duplicates.
6. Classify event type.
7. Post a balanced ledger transaction only when sufficiently validated.
8. Route ambiguous messages to review.
9. Preserve source provenance and parser version.

### 4.2 Cash transaction entry
Minimum viable form:
- Date (defaults to current date/time)
- Direction: money received / money spent / transfer adjustment
- Amount
- Cash account
- Category or description
- Optional note

Do not require mood, situation, item list or utility to save a valid cash transaction. Offer optional enrichment later.

### 4.3 Purchase enrichment
A purchase may contain multiple items and may be funded by one or more transactions. Users can add:
- Item name
- Quantity / unit if useful
- Accounting category
- Nutritional class (food only)
- Behavioural function
- Situation and state
- Planned/unplanned
- Expected and actual duration
- Utility score (1–5)

### 4.4 Weekly analysis
Show:
- Confirmed income, expenditure and net cash flow
- Account balances and transfers
- Categorised and uncategorised spending
- Data completeness
- Behavioural patterns with evidence and confidence
- A small number of prioritized actions
- Evaluation status of prior recommendations

### 4.5 Annual Financial Wrapped
Produce a year-in-review from ledger and behavioural records, explicitly distinguishing verified totals from incomplete estimates. Include income, expenditure, net cash flow, category breakdown, account use, recurring patterns, savings progression where supportable, and useful purchase/behaviour insights.

## 5. MVP scope

### In scope
- PostgreSQL schema and migrations
- User ownership model
- Financial account setup
- Double-entry ledger posting
- Transfers, fees, reversals and corrections
- Manual cash transactions
- Source-message ingestion abstraction
- Parser run/provenance records
- Duplicate detection support
- Review queue for ambiguous events
- Purchase and item records
- Separate accounting, nutritional and behavioural classifications
- Behaviour observations
- Analysis periods, profiles, insights and evaluations
- Prompt versioning/configuration
- Acceptance test suite

### Out of scope for first engineering milestone
- Production SMS inbox permissions or Play Store distribution
- Telecel ingestion
- Bank feeds
- Social features or commercial accounts
- Advanced ML
- Fully autonomous AI agent actions
- Full UI polish

## 6. Initial product metrics

Accounting:
- Percentage of imported source messages successfully classified
- Duplicate prevention rate
- Percentage of posted transactions with source provenance
- Reconciliation discrepancy count
- Unclassified transaction count

Behavioural:
- Percentage of purchases with optional enrichment
- Insight evaluation completion rate
- Recommendation outcome trend
- Data coverage by week/month

Do not optimize for “number of insights generated”. Optimize for correctness, useful signal and reduced user effort.
