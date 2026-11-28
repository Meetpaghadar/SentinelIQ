from dataclasses import replace

import pytest

from sentineliq.contracts.query import (
    QueryAnalysis,
    QueryComplexity,
    QueryIntent,
    QueryPath,
    RetrievalStrategy,
)
from sentineliq.decision import (
    ChoiceDecision,
    ProbabilityDecision,
    ScoreDecision,
)
from sentineliq.decision.contracts import DecisionUsage
from sentineliq.querying import QueryPlanner


class FixedDecisionProvider:
    def __init__(
        self,
        *,
        choice: str,
        confidence: float,
    ) -> None:
        self.choice = choice
        self.confidence = confidence
        self.calls = 0

    def choose(self, **kwargs):
        del kwargs
        self.calls += 1

        return ChoiceDecision(
            choice=self.choice,
            confidence=self.confidence,
            probabilities={self.choice: self.confidence},
            usage=DecisionUsage(
                model="jev-test",
                input_tokens=340,
                output_tokens=38,
                latency_ms=1000.0,
            ),
        )

    def score(self, **kwargs):
        del kwargs

        return ScoreDecision(
            score=0.0,
            confidence=1.0,
            probabilities={},
        )

    def probability(self, **kwargs):
        del kwargs

        return ProbabilityDecision(probability=0.0)


class FailingDecisionProvider(FixedDecisionProvider):
    def choose(self, **kwargs):
        del kwargs
        self.calls += 1

        raise RuntimeError("jev unavailable")


def _factual_simple() -> QueryAnalysis:
    return QueryAnalysis(
        original_query="What is MFA?",
        normalized_query="What is MFA?",
        intent=QueryIntent.FACTUAL,
        complexity=QueryComplexity.SIMPLE,
    )


def test_jev_failure_uses_deterministic_plan() -> None:
    provider = FailingDecisionProvider(
        choice="fast",
        confidence=0.99,
    )

    planner = QueryPlanner(
        decision_provider=provider,
    )

    plan = planner.plan(_factual_simple())

    assert plan.path is QueryPath.NORMAL
    assert plan.rerank is True
    assert plan.routing_source == "deterministic_fallback"
    assert plan.routing_fallback_reason == "provider_error"

    assert provider.calls == 1
    assert plan.routing_api_calls == 1
    assert plan.routing_input_tokens is None
    assert plan.routing_output_tokens is None
    assert plan.routing_latency_ms is not None
    assert plan.routing_latency_ms >= 0


def test_low_confidence_preserves_normal_plan() -> None:
    provider = FixedDecisionProvider(
        choice="deep",
        confidence=0.2,
    )

    planner = QueryPlanner(
        decision_provider=provider,
    )

    plan = planner.plan(_factual_simple())

    assert plan.path is QueryPath.NORMAL
    assert plan.rerank is True
    assert plan.routing_source == "deterministic_fallback"
    assert plan.routing_fallback_reason == "low_confidence"

    assert provider.calls == 1
    assert plan.routing_api_calls == 1
    assert plan.routing_model == "jev-test"
    assert plan.routing_input_tokens == 340
    assert plan.routing_output_tokens == 38
    assert plan.routing_latency_ms is not None
    assert plan.routing_latency_ms >= 0


def test_low_confidence_preserves_deep_plan() -> None:
    analysis = replace(
        _factual_simple(),
        intent=QueryIntent.INVESTIGATION,
        complexity=QueryComplexity.DEEP,
    )

    planner = QueryPlanner(
        decision_provider=FixedDecisionProvider(
            choice="normal",
            confidence=0.2,
        )
    )

    plan = planner.plan(analysis)

    assert plan.path is QueryPath.DEEP
    assert plan.routing_fallback_reason == "low_confidence"


def test_low_confidence_preserves_temporal_strategy() -> None:
    analysis = replace(
        _factual_simple(),
        intent=QueryIntent.TEMPORAL,
    )

    planner = QueryPlanner(
        decision_provider=FixedDecisionProvider(
            choice="normal",
            confidence=0.2,
        )
    )

    plan = planner.plan(analysis)

    assert plan.path is QueryPath.DEEP
    assert plan.strategies == (
        RetrievalStrategy.TEMPORAL,
        RetrievalStrategy.HYBRID,
    )
    assert plan.routing_source == "deterministic_fallback"


def test_jev_cannot_force_fast_for_factual_query() -> None:
    provider = FixedDecisionProvider(
        choice="fast",
        confidence=0.99,
    )

    planner = QueryPlanner(
        decision_provider=provider,
    )

    plan = planner.plan(_factual_simple())

    assert plan.path is QueryPath.NORMAL
    assert plan.routing_source == "deterministic_fallback"
    assert plan.routing_fallback_reason == "unsafe_fast_route"

    assert provider.calls == 1
    assert plan.routing_api_calls == 1
    assert plan.routing_input_tokens == 340
    assert plan.routing_output_tokens == 38


@pytest.mark.parametrize(
    ("choice", "expected_path", "expected_strategies"),
    [
        (
            "normal",
            QueryPath.NORMAL,
            (RetrievalStrategy.HYBRID,),
        ),
        (
            "deep",
            QueryPath.DEEP,
            (RetrievalStrategy.HYBRID,),
        ),
        (
            "temporal",
            QueryPath.DEEP,
            (
                RetrievalStrategy.TEMPORAL,
                RetrievalStrategy.HYBRID,
            ),
        ),
        (
            "graph",
            QueryPath.DEEP,
            (
                RetrievalStrategy.GRAPH,
                RetrievalStrategy.HYBRID,
            ),
        ),
        (
            "sql",
            QueryPath.NORMAL,
            (
                RetrievalStrategy.SQL,
                RetrievalStrategy.HYBRID,
            ),
        ),
    ],
)
def test_jev_selects_route(
    choice: str,
    expected_path: QueryPath,
    expected_strategies: tuple[RetrievalStrategy, ...],
) -> None:
    provider = FixedDecisionProvider(
        choice=choice,
        confidence=0.95,
    )

    planner = QueryPlanner(decision_provider=provider)

    plan = planner.plan(_factual_simple())

    assert plan.path is expected_path
    assert plan.strategies == expected_strategies
    assert plan.routing_source == "jev"
    assert plan.routing_choice == choice
    assert plan.routing_confidence == 0.95
    assert plan.routing_fallback_reason is None

    assert provider.calls == 1
    assert plan.routing_api_calls == 1
    assert plan.routing_model == "jev-test"
    assert plan.routing_input_tokens == 340
    assert plan.routing_output_tokens == 38
    assert plan.routing_latency_ms is not None
    assert plan.routing_latency_ms >= 0


def test_conversational_fast_route_bypasses_jev() -> None:
    analysis = replace(
        _factual_simple(),
        original_query="Thank you",
        normalized_query="Thank you",
        intent=QueryIntent.CONVERSATIONAL,
    )

    provider = FixedDecisionProvider(
        choice="fast",
        confidence=0.99,
    )

    planner = QueryPlanner(
        decision_provider=provider,
    )

    plan = planner.plan(analysis)

    assert plan.path is QueryPath.FAST
    assert plan.rerank is False
    assert plan.parent_expansion is False

    assert plan.routing_source == "deterministic"
    assert plan.routing_choice is None
    assert plan.routing_confidence is None
    assert plan.routing_fallback_reason is None

    assert provider.calls == 0
    assert plan.routing_api_calls == 0
    assert plan.routing_model is None
    assert plan.routing_input_tokens is None
    assert plan.routing_output_tokens is None
    assert plan.routing_latency_ms is None


def test_invalid_choice_uses_fallback() -> None:
    planner = QueryPlanner(
        decision_provider=FixedDecisionProvider(
            choice="invalid",
            confidence=0.99,
        )
    )

    plan = planner.plan(_factual_simple())

    assert plan.path is QueryPath.NORMAL
    assert plan.routing_fallback_reason == "invalid_choice"
    assert plan.routing_api_calls == 1
    assert plan.routing_input_tokens == 340
    assert plan.routing_output_tokens == 38


@pytest.mark.parametrize(
    "confidence",
    [
        -0.1,
        1.1,
        float("nan"),
        float("inf"),
    ],
)
def test_invalid_confidence_uses_fallback(
    confidence: float,
) -> None:
    planner = QueryPlanner(
        decision_provider=FixedDecisionProvider(
            choice="deep",
            confidence=confidence,
        )
    )

    plan = planner.plan(_factual_simple())

    assert plan.path is QueryPath.NORMAL
    assert plan.routing_fallback_reason == "invalid_confidence"
    assert plan.routing_api_calls == 1


def test_deterministic_routing_metadata() -> None:
    plan = QueryPlanner().plan(_factual_simple())

    assert plan.routing_source == "deterministic"
    assert plan.routing_choice is None
    assert plan.routing_confidence is None
    assert plan.routing_fallback_reason is None

    assert plan.routing_api_calls == 0
    assert plan.routing_model is None
    assert plan.routing_input_tokens is None
    assert plan.routing_output_tokens is None
    assert plan.routing_latency_ms is None
