"""Candidate filtering (pipeline steps 1-2 of INGESTION_SPEC section 3).

Classifies a candidate message BEFORE anything is persisted:

  financial  -- known financial sender/pattern; continue down the pipeline
  otp        -- authentication code message; never collected, never stored
  unrelated  -- not a financial message; never collected, never stored

INGESTION_SPEC section 7 forbids collecting OTPs as transaction records and
avoiding capture of unrelated personal messages, so both classes are dropped
at this boundary: no source_messages row, no parser run, no ledger effect.

The patterns below are deliberately conservative and documented as SYNTHETIC:
they match the development fixture format only. INGESTION_SPEC section 8
forbids inferring real-world parser rules from one message, so production
patterns must come from a verified, redacted sample set (Milestone 2+ work).
"""

from __future__ import annotations

import re

from app.ingestion.models import CandidateMessage

classifications = ("financial", "otp", "unrelated")

# Senders the capture layer may tag as financial. Synthetic fixture senders.
FINANCIAL_SENDERS = frozenset({"MTNMoMo", "MoMo", "TELECEL-CASH"})

# Content markers that keep a message financial even if the sender tag is
# generic (e.g. a notification relay): MoMo wording plus an amount.
FINANCIAL_BODY_MARKERS = (
    re.compile(r"\bMoMo\b", re.IGNORECASE),
    re.compile(r"\bGHS\s*\d|\d+\.\d{2}\b"),
)

# OTP / authentication-code patterns. Checked FIRST: an OTP can arrive with
# the same sender as financial messages, so content decides (AT-038).
OTP_PATTERNS = (
    re.compile(r"\bOTP\b", re.IGNORECASE),
    re.compile(r"\bone[- ]time (?:code|pin|password)\b", re.IGNORECASE),
    re.compile(r"\bverification code\b", re.IGNORECASE),
    re.compile(r"\bcode is[: ]*\d{4,8}\b", re.IGNORECASE),
    re.compile(r"\bdo not (?:share|disclose)\b.*\b(?:code|pin)\b", re.IGNORECASE),
)


def classify_candidate(message: CandidateMessage) -> str:
    """Classify a candidate before persistence.

    Returns 'otp', 'unrelated' or 'financial'. Never raises on odd input:
    anything unrecognisable is 'unrelated'.
    """
    body = message.body or ""
    if any(p.search(body) for p in OTP_PATTERNS):
        return "otp"

    sender_known = message.sender in FINANCIAL_SENDERS
    body_financial = (
        any(p.search(body) for p in FINANCIAL_BODY_MARKERS)
        if body
        else False
    )
    if sender_known and body_financial:
        return "financial"
    if sender_known and not body.strip():
        # Financial sender with empty payload cannot be parsed meaningfully;
        # treat as unrelated rather than fabricating an event.
        return "unrelated"
    if not sender_known:
        return "unrelated"
    return "financial"
