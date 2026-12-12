"""Source adapter contract (INGESTION_SPEC section 2, platform boundary).

The ingestion domain must not depend on a particular mobile OS. A source
adapter is the ONLY component that touches a capture mechanism (Android SMS
inbox, authorised export/import, notification integration, test fixtures...);
everything downstream consumes CandidateMessage values through this contract.

No production inbox capture is implemented here: device OS, permission model
and real message formats are unverified (AGENT_HANDOFF design constraints).
"""

from __future__ import annotations

from typing import Iterable, Protocol, Sequence

from app.ingestion.models import CandidateMessage


class SourceAdapter(Protocol):
    """Anything that can surface candidate messages for ingestion."""

    def iter_candidates(self) -> Iterable[CandidateMessage]:
        """Yield candidate messages, oldest first when order is known."""
        ...


class ListFixtureAdapter:
    """Dev/test adapter over an in-memory list (INGESTION_SPEC section 8:
    synthetic fixtures first). Also the shape an export/import adapter will
    take: a bounded list of candidates delivered in one pass."""

    def __init__(self, messages: Sequence[CandidateMessage]) -> None:
        self._messages = list(messages)

    def iter_candidates(self) -> Iterable[CandidateMessage]:
        yield from self._messages
