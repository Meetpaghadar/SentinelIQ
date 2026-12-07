from unittest.mock import Mock
from uuid import uuid4

import pytest

from sentineliq.contracts.query import (
    QueryIntent,
    QueryPath,
    QueryPlan,
    RetrievalStrategy,
)
from sentineliq.evidence.adapter import EvidenceAdapter
from sentineliq.querying.analyzer import QueryAnalyzer
from sentineliq.querying.graph_executor import GraphRetrievalExecutor
from sentineliq.retrieval.access import RetrievalAccessScope
from sentineliq.retrieval.graph import GraphFact


@pytest.mark.parametrize(
    "question",
    [
        "Which systems are related to AUD-2026-014?",
        "Who owns Payment Gateway?",
        "Which control is related to AUD-2026-014?",
        "Which policy supports MFA Control?",
    ],
)
def test_graph_intent(question):
    analysis = QueryAnalyzer().analyze(question)

    assert analysis.intent is QueryIntent.RELATIONSHIP
    assert analysis.relationship_intent
    assert not analysis.temporal_intent


def test_audit_id_does_not_trigger_temporal():
    analysis = QueryAnalyzer().analyze("Tell me about AUD-2026-014")

    assert not analysis.temporal_intent


def test_real_year_still_triggers_temporal():
    analysis = QueryAnalyzer().analyze("Which systems were related to AUD-2026-014 in 2025?")

    assert analysis.temporal_intent
    assert analysis.relationship_intent


def test_graph_executor_preserves_evidence():
    tenant_id = uuid4()
    document_id = uuid4()
    version_id = uuid4()
    chunk_id = uuid4()

    scope = RetrievalAccessScope(
        tenant_id=tenant_id,
        allowed_document_ids=frozenset({document_id}),
        policies_resolved=True,
    )

    executor = GraphRetrievalExecutor()

    retriever = Mock()

    retriever.search.return_value = [
        GraphFact(
            edge_id=uuid4(),
            source="Payment Gateway",
            relationship="OWNED_BY",
            target="Payments Team",
            depth=1,
            document_id=document_id,
            document_title="Compliance Register",
            version_id=version_id,
            version_number=1,
            chunk_id=chunk_id,
            excerpt="Payment Gateway is owned by Payments Team.",
        )
    ]

    executor._retriever = retriever

    result = executor.execute(
        session=Mock(),
        tenant_id=tenant_id,
        query="Who owns Payment Gateway?",
        plan=QueryPlan(
            path=QueryPath.DEEP,
            strategies=(RetrievalStrategy.GRAPH,),
        ),
        access_scope=scope,
    )

    evidence = EvidenceAdapter().build(
        results=result.results,
        tenant_id=tenant_id,
        access_scope=scope,
    )

    assert len(evidence) == 1
    assert evidence[0].retrieval_method is RetrievalStrategy.GRAPH
    assert evidence[0].document_id == document_id
    assert evidence[0].version_id == version_id
    assert evidence[0].chunk_id == chunk_id
    assert evidence[0].authorization_verified

    assert retriever.search.call_args.kwargs["match_query"]
    assert retriever.search.call_args.kwargs["max_depth"] == 2


@pytest.mark.parametrize(
    "strategy",
    [
        RetrievalStrategy.TEMPORAL,
        RetrievalStrategy.SQL,
    ],
)
def test_mixed_graph_strategy_rejected(strategy):
    tenant_id = uuid4()

    executor = GraphRetrievalExecutor()

    with pytest.raises(ValueError, match="Mixed specialized"):
        executor.execute(
            session=Mock(),
            tenant_id=tenant_id,
            query="Mixed retrieval query",
            plan=QueryPlan(
                path=QueryPath.DEEP,
                strategies=(
                    RetrievalStrategy.GRAPH,
                    strategy,
                ),
            ),
            access_scope=RetrievalAccessScope(
                tenant_id=tenant_id,
            ),
        )
