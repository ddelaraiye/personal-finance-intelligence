"""Parser registry: maps a provider to its message parser."""

from __future__ import annotations

from app.ingestion.models import CandidateMessage, ParserOutput
from app.ingestion.parsers import mtn_sms


class ParserNotFoundError(LookupError):
    """No parser registered for the candidate's provider."""


_REGISTRY: dict[str, "object"] = {}


def register(provider: str, parser: "object") -> None:
    """Register (or replace) the parser for a provider."""
    _REGISTRY[provider.upper()] = parser


def parse_candidate(message: CandidateMessage) -> ParserOutput:
    """Run the registered provider parser over a candidate message."""
    parser = _REGISTRY.get(message.provider.upper())
    if parser is None:
        raise ParserNotFoundError(
            f"no parser registered for provider {message.provider!r}"
        )
    return parser.parse_message(message)


register("MTN", mtn_sms)
