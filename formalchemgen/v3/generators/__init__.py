"""Shared proposal interface for deterministic, budgeted search."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from ..contracts import MechanismCandidate
from ..contracts.verdict import layer_properties

# Derive codes from the same closed vocabulary used to validate verdicts.
FeedbackReason = StrEnum("FeedbackReason", {
    code: code for spec in layer_properties().values()
    for code in spec["properties"]["reason_codes"]["items"]["enum"]
})


@dataclass(frozen=True, slots=True)
class ProposerBudget:
    max_candidates: int = 64
    max_rounds: int = 3
    cpu_seconds: int = 120
    random_seed: int = 0

    def __post_init__(self):
        for value, limit in ((self.max_candidates, 64), (self.max_rounds, 3), (self.cpu_seconds, 120)):
            if type(value) is not int or not 1 <= value <= limit:
                raise ValueError("proposal budget outside limits")
        if type(self.random_seed) is not int or self.random_seed < 0:
            raise ValueError("invalid random seed")


@dataclass(frozen=True, slots=True)
class ValidationFeedback:
    candidate_sha256: str
    reasons: tuple[FeedbackReason, ...]


@dataclass(frozen=True, slots=True)
class OracleFixture:
    request: Mapping[str, object]
    response: Mapping[str, object]


class MechanismProposer(Protocol):
    def propose(self, problem: Mapping[str, object], *, budget: ProposerBudget,
                feedback: tuple[ValidationFeedback, ...] = (),
                fixtures: tuple[OracleFixture, ...] = ()) -> Iterable[MechanismCandidate]:
        """Yield proposals in deterministic order under the shared task budget."""
        ...
