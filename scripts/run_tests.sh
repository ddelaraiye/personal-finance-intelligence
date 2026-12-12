#!/usr/bin/env bash
# Run the acceptance test suite against a FRESH test database.
#
# Requires a reachable PostgreSQL server (start one with:
#   python scripts/start_dev_db.py
# or point PFI_TEST_DSN at any server).
#
# Environment:
#   PFI_TEST_DSN  server DSN used to (re)create the throwaway test database
#                 (default: postgresql://postgres@localhost:5432/postgres)
#   PFI_TEST_DB   name of the throwaway database (default: pfi_test)
#
# Examples:
#   ./scripts/run_tests.sh            # run all tests verbosely
#   ./scripts/run_tests.sh -k AT-014  # run a subset
set -euo pipefail
cd "$(dirname "$0")/.."

export PFI_TEST_DSN="${PFI_TEST_DSN:-postgresql://postgres@localhost:5432/postgres}"
export PFI_TEST_DB="${PFI_TEST_DB:-pfi_test}"

python -m pytest -v "$@"
