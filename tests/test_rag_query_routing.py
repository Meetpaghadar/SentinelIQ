from typing import cast
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from sentineliq.contracts import (
    AuthorizationContext,
    GenerationResult,
)
from sentineliq.contracts.query import QueryPath
from sentineliq.decision.contracts import ChoiceDecision
from sentineliq.evidence.verifier import EvidenceVerifier
from sentineliq.querying import (
    QueryAnalyzer,
    QueryPlanner,
)
from sentineliq.rag.service import RAGService
from sentineliq.retrieval.models import RetrievalResult


class RecordingRetrievalService:
    def __init__(self) -> None:
        self.hybrid_calls = 0
        self.full_calls = 0
        self.last_access_scope = None
        self.last_limit = None

    def search_hybrid(
        self,
        *,
        session: Session,
        tenant_id,
        query: str,
        limit: int,
        access_scope=None,
        candidate_k=None,
    ):
        del session, tenant_id, query, candidate_k

        self.hybrid_calls += 1
        self.last_access_scope = access_scope
        self.last_limit = limit

        return []

    def search(
        self,
        *,
        session: Session,
        tenant_id,
        query: str,
        limit: int,
        access_scope=None,
        candidate_k=None,
        rerank=True,
        parent_expansion=True,
    ):
        del session, tenant_id, query, candidate_k
        del rerank, parent_expansion

        self.full_calls += 1
        self.last_access_scope = access_scope
        self.last_limit = limit

        return [
            RetrievalResult(
                chunk_id=uuid4(),
                document_id=TEST_DOCUMENT_ID,
                document_title="Policy",
                document_version_id=uuid4(),
                version_number=1,
                page_number=1,
                content="Employees must use MFA.",
                similarity=0.9,
                retrieval_method="dense+bm25+parent",
            )
        ]


class FakeGenerator:
    def __init__(self) -> None:
        self.calls = 0

    def generate(self, request) -> GenerationResult:
        del request

        self.calls += 1

        return GenerationResult(
            text="Employees must use MFA. [1]",
            provider="test",
            model="test",
        )


TEST_DOCUMENT_ID = uuid4()


def _test_verifier() -> EvidenceVerifier:
    provider = MagicMock()
    provider.choose.return_value = ChoiceDecision(
        choice="supported",
        confidence=0.99,
        probabilities={"supported": 1.0},
    )
    return EvidenceVerifier(decision_provider=provider)


def _session() -> Session:
    session = MagicMock()
    session.execute.return_value = [(TEST_DOCUMENT_ID, None)]
    session.scalars.return_value.all.return_value = [TEST_DOCUMENT_ID]
    return cast(Session, session)


def _authorization(tenant_id):
    return AuthorizationContext(
        tenant_id=tenant_id,
        user_id=uuid4(),
        permissions=frozenset({"knowledge:query"}),
    )


def test_rag_factual_simple_question_uses_full_retrieval_path() -> None:
    retrieval = RecordingRetrievalService()
    generator = FakeGenerator()

    service = RAGService(
        retrieval,
        evidence_verifier=_test_verifier(),
        generation_provider=generator,
        query_planner=QueryPlanner(enable_rewrite=False),
    )

    analysis = QueryAnalyzer().analyze("What is MFA?")
    plan = QueryPlanner().plan(analysis)

    assert plan.path is QueryPath.NORMAL
    assert plan.rerank is True
    assert plan.parent_expansion is True

    tenant_id = uuid4()

    result = service.answer(
        session=_session(),
        tenant_id=tenant_id,
        question="What is MFA?",
        authorization=_authorization(tenant_id),
    )

    assert retrieval.hybrid_calls == 0
    assert retrieval.full_calls == 1
    assert generator.calls == 1
    assert result.citations


def test_rag_conversational_question_bypasses_retrieval() -> None:
    retrieval = RecordingRetrievalService()
    generator = FakeGenerator()
    decision_provider = MagicMock()

    planner = QueryPlanner(
        enable_rewrite=False,
        decision_provider=decision_provider,
    )

    service = RAGService(
        retrieval,
        evidence_verifier=_test_verifier(),
        generation_provider=generator,
        query_planner=planner,
    )

    analysis = QueryAnalyzer().analyze("Thanks for the help")
    plan = planner.plan(analysis)

    assert plan.path is QueryPath.FAST
    assert plan.rerank is False
    assert plan.parent_expansion is False

    tenant_id = uuid4()

    result = service.answer(
        session=_session(),
        tenant_id=tenant_id,
        question="Thanks for the help",
        authorization=_authorization(tenant_id),
    )

    # No retrieval, generation, or external decision calls.
    assert retrieval.hybrid_calls == 0
    assert retrieval.full_calls == 0
    assert generator.calls == 0
    decision_provider.choose.assert_not_called()

    # Correct execution and routing metadata.
    assert result.selected_path == "fast"
    assert result.executed_path == "fast"
    assert result.routing_source == "deterministic"
    assert result.routing_api_calls == 0

    assert result.routing_choice is None
    assert result.routing_confidence is None
    assert result.routing_fallback_reason is None
    assert result.routing_model is None
    assert result.routing_input_tokens is None
    assert result.routing_output_tokens is None
    assert result.routing_latency_ms is None

    # No evidence or generation was required.
    assert result.final_result_count == 0
    assert result.citations == []
    assert result.techniques == ()
    assert result.degraded is False
    assert result.generation_provider is None
    assert result.generation_model is None
    assert result.input_tokens is None
    assert result.output_tokens is None

    assert result.answer == ("You're welcome! Let me know if you need anything else.")

    assert result.total_rag_latency_ms is not None
    assert result.total_rag_latency_ms >= 0


def test_rag_normal_question_uses_full_retrieval_path() -> None:
    retrieval = RecordingRetrievalService()
    generator = FakeGenerator()

    service = RAGService(
        retrieval,
        evidence_verifier=_test_verifier(),
        generation_provider=generator,
        query_planner=QueryPlanner(enable_rewrite=False),
    )

    question = (
        "Explain the company password policy for remote contractors "
        "and vendors in production systems."
    )

    analysis = QueryAnalyzer().analyze(question)
    plan = QueryPlanner().plan(analysis)

    assert plan.path is QueryPath.NORMAL
    assert plan.rerank is True
    assert plan.parent_expansion is True

    tenant_id = uuid4()

    result = service.answer(
        session=_session(),
        tenant_id=tenant_id,
        question=question,
        authorization=_authorization(tenant_id),
    )

    assert retrieval.hybrid_calls == 0
    assert retrieval.full_calls == 1
    assert generator.calls == 1
    assert result.citations


def test_rag_passes_authorization_scope_to_retrieval() -> None:
    retrieval = RecordingRetrievalService()

    service = RAGService(
        retrieval,
        evidence_verifier=_test_verifier(),
        generation_provider=FakeGenerator(),
        query_planner=QueryPlanner(enable_rewrite=False),
    )

    tenant_id = uuid4()

    authorization = AuthorizationContext(
        tenant_id=tenant_id,
        user_id=uuid4(),
        permissions=frozenset({"knowledge:query"}),
    )

    service.answer(
        session=_session(),
        tenant_id=tenant_id,
        question="What is MFA?",
        authorization=authorization,
    )

    assert retrieval.last_access_scope is not None
    assert retrieval.last_access_scope.tenant_id == tenant_id


@pytest.mark.parametrize(
    "question",
    [
        "What is MFA?",
        "Good evening!",
    ],
)
def test_rag_requires_query_permission(
    question: str,
) -> None:
    retrieval = RecordingRetrievalService()
    generator = FakeGenerator()
    decision_provider = MagicMock()

    service = RAGService(
        retrieval,
        evidence_verifier=_test_verifier(),
        generation_provider=generator,
        query_planner=QueryPlanner(
            decision_provider=decision_provider,
        ),
    )

    tenant_id = uuid4()

    with pytest.raises(
        PermissionError,
        match="knowledge:query",
    ):
        service.answer(
            session=_session(),
            tenant_id=tenant_id,
            question=question,
            authorization=AuthorizationContext(
                tenant_id=tenant_id,
                user_id=uuid4(),
            ),
        )

    assert retrieval.full_calls == 0
    assert retrieval.hybrid_calls == 0
    assert generator.calls == 0
    decision_provider.choose.assert_not_called()


def test_rag_propagates_requested_limit() -> None:
    retrieval = RecordingRetrievalService()

    service = RAGService(
        retrieval,
        evidence_verifier=_test_verifier(),
        generation_provider=FakeGenerator(),
        query_planner=QueryPlanner(),
    )

    tenant_id = uuid4()

    service.answer(
        session=_session(),
        tenant_id=tenant_id,
        question="What is MFA?",
        authorization=_authorization(tenant_id),
        limit=11,
    )

    assert retrieval.last_limit == 11
