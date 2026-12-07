from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from sentineliq.contracts.query import (
    QueryIntent,
    QueryPath,
    QueryPlan,
    RetrievalStrategy,
)
from sentineliq.querying.analyzer import QueryAnalyzer
from sentineliq.querying.temporal_executor import (
    TemporalExecutionUnavailable,
    TemporalRetrievalExecutor,
)
from sentineliq.retrieval.access import RetrievalAccessScope


@pytest.mark.parametrize(
    "query",
    [
        "Show version 2 of Security Policy",
        "Compare version 1 and version 3 of Security Policy",
        "What was the previous policy?",
        "What is the current policy?",
        "What was the policy yesterday?",
        "What was the policy last month?",
    ],
)
def test_temporal_query_detected(query):
    analysis = QueryAnalyzer().analyze(query)

    assert analysis.intent is QueryIntent.TEMPORAL
    assert analysis.temporal_intent


@pytest.mark.parametrize(
    "query",
    [
        "What was the policy last year?",
        "What was the policy yesterday?",
        "What is the policy as of 2099-01-01?",
        "What is the policy in 2099?",
        "Compare policies in 2024 and 2099",
        "Compare version 1 and version 2 in 2024",
    ],
)
def test_unsupported_temporal_request_never_retrieves(query):
    tenant_id = uuid4()

    backend = Mock()

    executor = TemporalRetrievalExecutor(backend)

    with pytest.raises(TemporalExecutionUnavailable):
        executor.execute(
            session=Mock(),
            tenant_id=tenant_id,
            query=query,
            plan=QueryPlan(
                path=QueryPath.DEEP,
                strategies=(
                    RetrievalStrategy.TEMPORAL,
                    RetrievalStrategy.HYBRID,
                ),
            ),
            access_scope=RetrievalAccessScope(
                tenant_id=tenant_id,
                allowed_document_ids=frozenset({uuid4()}),
                policies_resolved=True,
            ),
        )

    backend.execute.assert_not_called()


def test_current_year_period_excludes_future_dates():
    now = datetime.now(timezone.utc)

    backend = Mock()

    backend.execute.return_value.degraded = False
    backend.execute.return_value.results = []

    tenant_id = uuid4()

    executor = TemporalRetrievalExecutor(backend)

    executor.execute(
        session=Mock(),
        tenant_id=tenant_id,
        query=f"What was the policy in {now.year}?",
        plan=QueryPlan(
            path=QueryPath.DEEP,
            strategies=(
                RetrievalStrategy.TEMPORAL,
                RetrievalStrategy.HYBRID,
            ),
        ),
        access_scope=RetrievalAccessScope(
            tenant_id=tenant_id,
            allowed_document_ids=frozenset({uuid4()}),
            policies_resolved=True,
        ),
    )

    scope = backend.execute.call_args.kwargs["access_scope"]

    assert scope.snapshot.period_end is not None
    assert scope.snapshot.period_end <= datetime.now(timezone.utc)
