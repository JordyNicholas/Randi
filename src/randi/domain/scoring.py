"""Score outcome mapped onto CaseResult honesty fields. No output payload."""

from __future__ import annotations

from typing import Self

from pydantic import model_validator

from randi.domain.models import DomainModel


class ScoreOutcome(DomainModel):
    passed: bool | None = None
    abstained: bool | None = None
    correct: bool | None = None
    error: str | None = None

    @model_validator(mode="after")
    def three_state_honesty(self) -> Self:
        if self.error is not None and (
            self.passed is not None
            or self.abstained is not None
            or self.correct is not None
        ):
            raise ValueError(
                "if error is not None, passed, abstained, and correct must be None"
            )
        if self.abstained is True and self.correct is not None:
            raise ValueError("abstained=True requires correct=None")
        return self
