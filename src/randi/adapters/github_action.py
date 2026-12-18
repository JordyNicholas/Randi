"""Map Randi CLI exit codes onto GitHub Actions job outcomes (NFR-13)."""

from __future__ import annotations

from dataclasses import dataclass

_CLI_APPROVE = 0
_CLI_INCONCLUSIVE = 10

INCONCLUSIVE_WARNING = (
    "::warning::Randi gate is INCONCLUSIVE (not enough evidence to APPROVE or BLOCK)"
)


@dataclass(frozen=True, slots=True)
class GitHubJobOutcome:
    job_exit: int
    warning: str | None


def map_cli_exit(cli_exit: int, *, strict: bool) -> GitHubJobOutcome:
    """Translate CLI codes to an Actions job exit.

    0 (APPROVE) succeeds. 10 (INCONCLUSIVE) warns and succeeds unless
    ``strict`` is true. 20 (BLOCK) and 2 (usage/contract/infra) fail the job.
    """
    if cli_exit == _CLI_APPROVE:
        return GitHubJobOutcome(job_exit=0, warning=None)
    if cli_exit == _CLI_INCONCLUSIVE:
        return GitHubJobOutcome(
            job_exit=1 if strict else 0,
            warning=INCONCLUSIVE_WARNING,
        )
    return GitHubJobOutcome(job_exit=1, warning=None)
