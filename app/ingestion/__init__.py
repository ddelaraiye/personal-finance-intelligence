"""Ingestion pipeline package (Milestone 2: acquisition foundation).

Public surface:
  CandidateMessage, ParserOutput, IngestOutcome  -- contracts (INGESTION_SPEC)
  SourceAdapter, ListFixtureAdapter              -- platform boundary (section 2)
  classify_candidate                             -- pre-persistence filter
  parse_candidate                                -- provider parser registry
  IngestionService                               -- pipeline + review workflow
  record_manual_cash_transaction                 -- manual cash source
  NON_FINANCIAL_EVENTS                           -- parsed but never posted
"""

from app.ingestion.adapters import ListFixtureAdapter, SourceAdapter
from app.ingestion.filters import classify_candidate
from app.ingestion.manual import record_manual_cash_transaction
from app.ingestion.models import (
    EVENT_TYPES,
    CandidateMessage,
    IngestOutcome,
    ParserOutput,
)
from app.ingestion.parsers import ParserNotFoundError, parse_candidate
from app.ingestion.service import (
    ApprovalError,
    IngestionService,
    NON_FINANCIAL_EVENTS,
    create_ingestion_enabled_account,
)

__all__ = [
    "EVENT_TYPES",
    "NON_FINANCIAL_EVENTS",
    "ApprovalError",
    "CandidateMessage",
    "IngestOutcome",
    "IngestionService",
    "ListFixtureAdapter",
    "ParserNotFoundError",
    "ParserOutput",
    "SourceAdapter",
    "classify_candidate",
    "create_ingestion_enabled_account",
    "parse_candidate",
    "record_manual_cash_transaction",
]
