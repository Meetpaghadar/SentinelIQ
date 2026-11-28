from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class DecisionUsage:
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: float | None = None


@dataclass(frozen=True, slots=True)
class ChoiceDecision:
    choice: str
    confidence: float
    probabilities: dict[str, float]
    usage: DecisionUsage | None = None


@dataclass(frozen=True, slots=True)
class ScoreDecision:
    score: float
    confidence: float
    probabilities: dict[str, float]
    usage: DecisionUsage | None = None


@dataclass(frozen=True, slots=True)
class ProbabilityDecision:
    probability: float
    usage: DecisionUsage | None = None


class DecisionProvider(Protocol):
    def choose(
        self,
        *,
        state: object,
        instructions: str,
        choices: dict[str, str],
    ) -> ChoiceDecision: ...

    def score(
        self,
        *,
        state: object,
        instructions: str,
        levels: list[str],
    ) -> ScoreDecision: ...

    def probability(
        self,
        *,
        state: object,
        instructions: str,
        true_description: str | None = None,
        false_description: str | None = None,
    ) -> ProbabilityDecision: ...
