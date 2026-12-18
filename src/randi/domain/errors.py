"""Typed domain errors (no transport/HTTP types)."""

from __future__ import annotations


class DomainError(Exception):
    """Base class for domain failures."""


class ContractError(DomainError):
    """Invalid data contract (pairing, paths, schema, or config)."""


class QueryBudgetExceeded(ContractError):
    """Holdout query budget exhausted. Message must not include case text or ids."""
