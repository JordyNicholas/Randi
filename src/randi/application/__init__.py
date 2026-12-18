"""Application services. Depend on ports, not adapters (ADR 0002)."""

from randi.application.orchestrator import run_trusted

__all__ = ["run_trusted"]
