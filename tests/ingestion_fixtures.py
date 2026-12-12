"""Synthetic MTN MoMo fixture messages (INGESTION_SPEC section 8).

All data below is synthetic: senders, wallet identifiers, names, references
and timestamps are invented for development and tests only. They match the
fixture grammar documented in app/ingestion/parsers/mtn_sms.py. No real
message samples were used, per the spec's prohibition on inferring parser
rules from unverified wording.

Wallet identifiers:
  0555000001 -> MTN MoMo Wallet 1 (test binds this external_key)
  0555000002 -> MTN MoMo Wallet 2
  0999000999 -> deliberately unmapped (wallet identity unresolved)
"""

from app.ingestion.models import CandidateMessage

WALLET_1 = "0555000001"
WALLET_2 = "0555000002"
UNMAPPED_WALLET = "0999000999"


def _mtn(body: str, received_at: str | None = None) -> CandidateMessage:
    return CandidateMessage(provider="MTN", sender="MTNMoMo", body=body, received_at=received_at)


def payment_message(ref: str, wallet: str = WALLET_1, amount: str = "25.50", at: str = "2026-12-01 10:30:00") -> CandidateMessage:
    return _mtn(
        f"MoMo Payment Confirmed. GHS {amount} paid to SPACEFOOD on {at}. "
        f"Ref: {ref}. Wallet: {wallet}. Fee: GHS 0.00. Balance: GHS 974.50.",
        received_at="2026-12-01T10:30:05+00:00",
    )


def credit_message(ref: str = "2601000002", wallet: str = WALLET_2) -> CandidateMessage:
    return _mtn(
        f"MoMo Credit Confirmed. GHS 500.00 received from AMA on "
        f"2026-12-01 09:00:00. Ref: {ref}. Wallet: {wallet}. Balance: GHS 1500.00.",
        received_at="2026-12-01T09:00:03+00:00",
    )


def transfer_message(ref: str = "2601000003", from_wallet: str = WALLET_1, to_wallet: str = WALLET_2) -> CandidateMessage:
    return _mtn(
        f"MoMo Transfer Confirmed. GHS 100.00 sent to wallet {to_wallet} on "
        f"2026-12-01 11:00:00. Ref: {ref}. Wallet: {from_wallet}. Balance: GHS 874.50.",
        received_at="2026-12-01T11:00:04+00:00",
    )


def cash_out_message(ref: str = "2601000004", wallet: str = WALLET_1) -> CandidateMessage:
    return _mtn(
        f"MoMo Cash Out Confirmed. GHS 100.00 withdrawn at KIOSK on "
        f"2026-12-01 12:00:00. Ref: {ref}. Wallet: {wallet}. Fee: GHS 1.00. "
        f"Balance: GHS 773.50.",
        received_at="2026-12-01T12:00:02+00:00",
    )


def cash_in_message(ref: str = "2601000005", wallet: str = WALLET_1) -> CandidateMessage:
    return _mtn(
        f"MoMo Cash In Confirmed. GHS 50.00 deposited at KIOSK on "
        f"2026-12-01 13:00:00. Ref: {ref}. Wallet: {wallet}. Balance: GHS 823.50.",
        received_at="2026-12-01T13:00:02+00:00",
    )


def balance_notification(wallet: str = WALLET_1) -> CandidateMessage:
    return _mtn(
        f"MoMo Balance Notification. Available balance: GHS 974.50 as of "
        f"2026-12-01 12:00:00. Wallet: {wallet}.",
        received_at="2026-12-01T12:00:10+00:00",
    )


def reversal_message(
    original_ref: str = "2601000001", ref: str = "2601000099", wallet: str = WALLET_1
) -> CandidateMessage:
    return _mtn(
        f"MoMo Reversal Confirmed. GHS 25.50 reversed for transaction "
        f"Ref: {original_ref} on 2026-12-01 14:00:00. Ref: {ref}. Wallet: {wallet}.",
        received_at="2026-12-01T14:00:03+00:00",
    )


def failed_message(ref: str = "2601000077", wallet: str = WALLET_1) -> CandidateMessage:
    return _mtn(
        f"MoMo Transaction Failed. GHS 300.00 payment to SPACEFOOD failed on "
        f"2026-12-01 15:00:00. Ref: {ref}. Wallet: {wallet}. "
        f"Reason: Insufficient balance.",
        received_at="2026-12-01T15:00:05+00:00",
    )


def unknown_financial_message() -> CandidateMessage:
    """From a financial sender, but matching no known fixture grammar."""
    return _mtn(
        "MoMo alert: something unusual happened on your wallet today.",
        received_at="2026-12-01T16:00:00+00:00",
    )


def otp_message() -> CandidateMessage:
    return _mtn(
        "Your MoMo OTP code is 482913. Do not share this code with anyone.",
        received_at="2026-12-01T16:05:00+00:00",
    )


def unrelated_message() -> CandidateMessage:
    return CandidateMessage(
        provider="MTN",
        sender="PERSONAL",
        body="Lunch tomorrow at the usual place?",
        received_at="2026-12-01T16:10:00+00:00",
    )


def unresolved_wallet_payment(ref: str = "2601000044") -> CandidateMessage:
    return payment_message(ref=ref, wallet=UNMAPPED_WALLET)


def same_amount_pair() -> tuple[CandidateMessage, CandidateMessage]:
    """AT-031: same amount, identical timestamp, different wallets/refs."""
    a = _mtn(
        "MoMo Payment Confirmed. GHS 20.00 paid to VENDOR on "
        "2026-12-02 08:00:00. Ref: 2602000001. Wallet: 0555000001. "
        "Fee: GHS 0.00. Balance: GHS 100.00.",
        received_at="2026-12-02T08:00:02+00:00",
    )
    b = _mtn(
        "MoMo Payment Confirmed. GHS 20.00 paid to VENDOR on "
        "2026-12-02 08:00:00. Ref: 2602000002. Wallet: 0555000002. "
        "Fee: GHS 0.00. Balance: GHS 100.00.",
        received_at="2026-12-02T08:00:03+00:00",
    )
    return a, b


def reworded_same_reference(ref: str = "2601000001") -> CandidateMessage:
    """Same fixture grammar and provider reference, different text.

    The differing balance line gives it a different content fingerprint, so
    it passes the message-level dedup and must be caught by the provider-
    reference (layer-2) dedup instead of posting twice.
    """
    return _mtn(
        f"MoMo Payment Confirmed. GHS 25.50 paid to SPACEFOOD on "
        f"2026-12-01 10:30:00. Ref: {ref}. Wallet: {WALLET_1}. "
        f"Fee: GHS 0.00. Balance: GHS 900.00.",
        received_at="2026-12-01T18:00:00+00:00",
    )
