"""Content-free infrastructure error codes (never include stdout or holdout)."""

from __future__ import annotations

INFRA_TIMEOUT = "timeout"
INFRA_NONZERO_EXIT = "nonzero_exit"
INFRA_OUTPUT_TRUNCATED = "output_truncated"
INFRA_MALFORMED_OUTPUT = "malformed_output"
INFRA_ERROR = "infra_error"

CACHE_SCHEMA_VERSION = 1
BUDGET_SCHEMA_VERSION = 3
BUDGET_SCHEMA_VERSION_V2 = 2
TRUSTED_RUN_SOURCE = "trusted-run"
