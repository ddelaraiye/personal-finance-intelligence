# Canonical Data Model

## 1. Design rules

- PostgreSQL is the initial relational store.
- Every user-owned row carries `owner_id`.
- Composite foreign keys enforce same-owner relationships where practical.
- Money is stored as integer minor units (`amount_minor`), not floating point.
- Currency is explicit (`GHS` initially).
- Timestamps use `timestamptz`; event time and ingestion time are separate.
- Source evidence is traceable.
- Financial transactions and behavioural observations are separate domains.
- Posted journal entries are immutable; corrections use reversal/compensating entries.

## 2. Entity catalogue

### Identity and accounts
- `app_profiles`: application-level user profile.
- `ledger_accounts`: chart of accounts (asset, liability, equity, income, expense).
- `financial_accounts`: user-facing wallet/cash account linked to a ledger account.

### Accounting
- `transactions`: business event header, event type, status, event time, description, links to reversal/transfer.
- `journal_entries`: debit/credit postings to ledger accounts.
- `transaction_categories`: accounting categories such as food, transport, utilities, education.

### Acquisition
- `transaction_sources`: provenance/source channel metadata.
- `source_messages`: captured source-message metadata and protected raw payload where retention is justified.
- `parser_runs`: versioned parsing attempts, confidence, extracted candidate data and review status.

### Purchase and behavioural enrichment
- `purchase_records`: purchase grouping, may be funded by multiple transactions.
- `purchase_items`: item-level detail.
- `classification_labels`: typed labels: nutritional or behavioural function.
- `item_classifications`: many-to-many item-label relationship.
- `behavior_observations`: situation, state, planned status, expected/actual duration, utility and regret.

### Intelligence and adaptation
- `analysis_periods`: time window and report run.
- `behavior_profiles`: current profile per user.
- `profile_snapshots`: historical profile states with evidence/confidence.
- `insights`: recommendations/observations with target metric and expected direction.
- `insight_evaluations`: baseline, outcome, window and contextual interpretation.
- `user_feedback`: explicit user response.
- `prompt_versions`: immutable prompt/instruction versions.
- `prompt_configurations`: active tunable parameters and selected prompt version.

## 3. Important relationships

- A financial account maps to exactly one ledger asset account.
- A transaction has one or more journal entries.
- A posted transaction must balance.
- A source message can have multiple parser runs as parser versions improve.
- A transaction may be sourced by one or more source records.
- A purchase record can be funded by multiple transactions.
- A purchase record contains one or more items when itemized.
- A purchase item may have multiple nutritional and behavioural labels.
- Behavioural observations are optional and do not determine accounting validity.
- An insight may have multiple evaluations across evaluation windows.
- An analysis period records which prompt version/configuration produced its analysis.

## 4. Classification separation

### Accounting category
Answers: what kind of financial expense/income is this?
Examples: food, transport, rent, utilities, education, health, income, fees.

### Nutritional class
Answers: what is the food physically/nutritionally?
Examples: carbohydrates, protein, vegetables, fat/oil, fibre, sugar, mixed meal, snack.

### Behavioural function
Answers: what role does this purchase play in the user's system?
Examples: stabilizer, convenience, leak risk, buffer, performance, social.

These are separate dimensions. Never store all three in one category column.

## 5. Suggested profile representation

A profile should be structured JSON with explicit evidence and confidence, not a list of permanent personality labels. Example shape:

```json
{
  "dominant_states": [
    {
      "label": "Tired",
      "confidence": 0.62,
      "observation_count": 8,
      "period": "last_6_weeks"
    }
  ],
  "possible_triggers": [
    {
      "label": "Social Weekend",
      "confidence": 0.48,
      "evidence": ["insight_eval_id_1", "observation_id_4"]
    }
  ],
  "response_preferences": {
    "directness": "moderate",
    "detail": "high"
  }
}
```

The example is illustrative, not an assertion about the user.

## 6. Data lifecycle and privacy

- Do not collect OTPs or unrelated SMS.
- Prefer extracting only transaction-relevant messages.
- Restrict access to raw message payloads.
- Do not expose raw message text in logs or analytics.
- Establish retention/deletion policy before production SMS ingestion.
- Avoid storing full phone numbers unless a concrete feature requires them.
- Enforce owner isolation at database and API layers.
