# Transaction Ingestion Specification

## 1. Initial sources

| Source | Initial support |
|---|---|
| MTN MoMo wallet 1 SMS | In scope |
| MTN MoMo wallet 2 SMS | In scope |
| Physical cash | Manual entry |
| Telecel Cash | Deferred |
| Bank feeds | Deferred |
| CSV/manual import | Useful development/test adapter |

Two MTN accounts share one phone. Account identity must be resolved from actual message structure, sender metadata, destination/recipient identifiers where safe, or explicit user mapping. If ambiguous, queue for review.

## 2. Platform boundary

The ingestion domain must not depend on a particular mobile operating system. Define an adapter contract so the capture implementation can later be Android SMS, a user-authorized export/import, notification integration where permitted, or another supported mechanism.

Do not assume iOS exposes inbox SMS to third-party apps. Do not build or promise production inbox capture until the device OS, permission model, platform policy and actual message formats are verified.

## 3. Pipeline

1. Capture/import candidate message.
2. Filter to known financial sender/source patterns.
3. Protect source payload.
4. Fingerprint and deduplicate.
5. Run provider-specific parser.
6. Validate parsed fields.
7. Resolve candidate financial account.
8. Determine event type.
9. Assign confidence and parser version.
10. If safe and unambiguous, create transaction and post ledger entries.
11. Otherwise mark `needs_review`.
12. Preserve source and parser provenance.

## 4. Parser output contract

Illustrative JSON:

```json
{
  "provider": "MTN",
  "candidate_account_key": "mtn_wallet_1",
  "event_type": "merchant_payment",
  "amount_minor": 2550,
  "fee_minor": 0,
  "currency": "GHS",
  "occurred_at": "2026-12-12T10:30:00+00:00",
  "provider_reference": "REDACTED-REFERENCE",
  "counterparty": "REDACTED-MERCHANT",
  "status": "completed",
  "confidence": 0.97,
  "requires_review": false,
  "parser_version": "mtn_sms_v0"
}
```

This is a contract example only. Do not assume actual MTN message wording or fields match it.

## 5. Event types to support

- `money_received`
- `money_sent`
- `merchant_payment`
- `wallet_transfer`
- `cash_withdrawal`
- `cash_deposit`
- `transaction_fee`
- `reversal`
- `failed_transaction`
- `balance_notification`
- `unknown`

A single SMS may describe a payment plus fee. The parser should expose components separately so accounting can post them correctly.

## 6. Validation

Required for posting:
- provider known
- event type supported
- amount valid and positive
- currency known
- event timestamp parseable or explicitly marked unknown
- account resolved
- completion status established
- event not duplicate
- journal mapping available

Unknown or ambiguous values must not be silently fabricated.

## 7. Security and retention

- Never collect or process OTPs as transaction records.
- Avoid capturing unrelated personal messages.
- Restrict raw payload access.
- Encrypt sensitive source data at rest where supported.
- Redact phone numbers, references, names and balances from debug logs.
- Do not ask the user to share unredacted SMS examples.
- Provide a clear deletion/retention mechanism before live deployment.

## 8. Development fixtures

Use synthetic fixtures first. When real samples are eventually needed, ask the user for a small set of redacted examples covering each transaction type. Remove names, phone numbers, references, balances and any authentication codes. Do not infer parser rules from one message alone.
