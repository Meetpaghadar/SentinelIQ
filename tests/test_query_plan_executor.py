from typing import cast
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from sentineliq.contracts.query import (
    QueryPath,
    QueryPlan,
    RetrievalStrategy,
)
from sentineliq.querying import QueryPlanExecutor
from sentineliq.querying.executor import RetrievalExecutionUnavailable
from sentineliq.retrieval.access import RetrievalAccessScope


class FakeRetrievalService:
    def __init__(self) -> None:
        self.hybrid_calls = 0
        self.full_calls = 0
        self.last_access_scope = None
        self.last_candidate_k = None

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
        del session, tenant_id, query, limit

        self.hybrid_calls += 1
        self.last_access_scope = access_scope
        self.last_candidate_k = candidate_k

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
        del session, tenant_id, query, limit, rerank, parent_expansion

        self.full_calls += 1
        self.last_access_scope = access_scope
        self.last_candidate_k = candidate_k

        return []


def _session() -> Session:
    return cast(Session, MagicMock())


def test_fast_path_uses_hybrid_without_full_pipeline() -> None:
    retrieval = FakeRetrievalService()
    executor = QueryPlanExecutor(retrieval)

    plan = QueryPlan(
        path=QueryPath.FAST,
        strategies=(RetrievalStrategy.HYBRID,),
        top_k=5,
        candidate_k=20,
        rerank=False,
        parent_expansion=False,
    )

    access_scope = RetrievalAccessScope(tenant_id=uuid4())

    execution = executor.execute(
        session=_session(),
        tenant_id=access_scope.tenant_id,
        query="What is MFA?",
        plan=plan,
        access_scope=access_scope,
    )

    assert retrieval.hybrid_calls == 1
    assert retrieval.full_calls == 0
    assert execution.executed_path is QueryPath.FAST
    assert execution.degraded is False
    assert retrieval.last_candidate_k == 20


def test_fast_path_with_parent_expansion_uses_configured_search() -> None:
    retrieval = FakeRetrievalService()
    executor = QueryPlanExecutor(retrieval)

    plan = QueryPlan(
        path=QueryPath.FAST,
        strategies=(RetrievalStrategy.HYBRID,),
        top_k=5,
        candidate_k=20,
        rerank=False,
        parent_expansion=True,
    )

    access_scope = RetrievalAccessScope(tenant_id=uuid4())

    execution = executor.execute(
        session=_session(),
        tenant_id=access_scope.tenant_id,
        query="What is MFA?",
        plan=plan,
        access_scope=access_scope,
    )

    assert retrieval.hybrid_calls == 0
    assert retrieval.full_calls == 1
    assert execution.executed_path is QueryPath.FAST


def test_normal_path_preserves_full_pipeline() -> None:
    retrieval = FakeRetrievalService()
    executor = QueryPlanExecutor(retrieval)

    plan = QueryPlan(
        path=QueryPath.NORMAL,
        strategies=(RetrievalStrategy.HYBRID,),
        top_k=5,
        candidate_k=40,
        rerank=True,
        parent_expansion=True,
    )

    access_scope = RetrievalAccessScope(tenant_id=uuid4())

    execution = executor.execute(
        session=_session(),
        tenant_id=access_scope.tenant_id,
        query="Explain the MFA policy.",
        plan=plan,
        access_scope=access_scope,
    )

    assert retrieval.hybrid_calls == 0
    assert retrieval.full_calls == 1
    assert execution.executed_path is QueryPath.NORMAL
    assert execution.degraded is False
    assert retrieval.last_candidate_k == 40


def test_executor_forwards_access_scope() -> None:
    retrieval = FakeRetrievalService()
    executor = QueryPlanExecutor(retrieval)

    tenant_id = uuid4()
    access_scope = RetrievalAccessScope(tenant_id=tenant_id)

    plan = QueryPlan(
        path=QueryPath.FAST,
        strategies=(RetrievalStrategy.HYBRID,),
        top_k=5,
        candidate_k=20,
        rerank=False,
        parent_expansion=False,
    )

    executor.execute(
        session=_session(),
        tenant_id=tenant_id,
        query="What is MFA?",
        plan=plan,
        access_scope=access_scope,
    )

    assert retrieval.last_access_scope is access_scope


def test_executor_rejects_cross_tenant_access_scope() -> None:
    retrieval = FakeRetrievalService()
    executor = QueryPlanExecutor(retrieval)

    plan = QueryPlan(
        path=QueryPath.FAST,
        strategies=(RetrievalStrategy.HYBRID,),
        top_k=5,
        candidate_k=20,
        rerank=False,
        parent_expansion=False,
    )

    with pytest.raises(ValueError, match="tenant"):
        executor.execute(
            session=_session(),
            tenant_id=uuid4(),
            query="What is MFA?",
            plan=plan,
            access_scope=RetrievalAccessScope(tenant_id=uuid4()),
        )

    assert retrieval.hybrid_calls == 0
    assert retrieval.full_calls == 0


def test_deep_path_currently_uses_full_pipeline() -> None:
    retrieval = FakeRetrievalService()
    executor = QueryPlanExecutor(retrieval)

    plan = QueryPlan(
        path=QueryPath.DEEP,
        strategies=(RetrievalStrategy.HYBRID,),
        top_k=8,
        candidate_k=60,
        rerank=True,
        parent_expansion=True,
    )

    access_scope = RetrievalAccessScope(tenant_id=uuid4())

    execution = executor.execute(
        session=_session(),
        tenant_id=access_scope.tenant_id,
        query="Investigate MFA controls.",
        plan=plan,
        access_scope=access_scope,
    )

    assert retrieval.full_calls == 1
    assert execution.executed_path is QueryPath.DEEP
    assert execution.degraded is False
    assert retrieval.last_candidate_k == 60


@pytest.mark.parametrize(
    ("strategy", "path", "query"),
    [
        (
            RetrievalStrategy.GRAPH,
            QueryPath.DEEP,
            "Which systems are affected by this policy?",
        ),
        (
            RetrievalStrategy.SQL,
            QueryPath.NORMAL,
            "How many findings are overdue?",
        ),
        (
            RetrievalStrategy.TEMPORAL,
            QueryPath.DEEP,
            "What was the policy in 2025?",
        ),
    ],
)
def test_unavailable_strategy_degrades_to_document_retrieval(
    strategy: RetrievalStrategy,
    path: QueryPath,
    query: str,
) -> None:
    retrieval = FakeRetrievalService()
    executor = QueryPlanExecutor(retrieval)

    plan = QueryPlan(
        path=path,
        strategies=(strategy, RetrievalStrategy.HYBRID),
        top_k=8 if path is QueryPath.DEEP else 5,
        candidate_k=60 if path is QueryPath.DEEP else 40,
        rerank=True,
        parent_expansion=True,
    )

    access_scope = RetrievalAccessScope(tenant_id=uuid4())

    execution = executor.execute(
        session=_session(),
        tenant_id=access_scope.tenant_id,
        query=query,
        plan=plan,
        access_scope=access_scope,
    )

    assert retrieval.full_calls == 1
    assert retrieval.hybrid_calls == 0

    assert execution.requested_path is path
    assert execution.executed_path is QueryPath.NORMAL
    assert execution.requested_strategies == plan.strategies

    assert execution.degraded is True
    assert execution.degradation_reason is not None
    assert strategy.value in execution.degradation_reason.lower()

    assert retrieval.last_access_scope is access_scope
    assert retrieval.last_candidate_k == plan.candidate_k


@pytest.mark.parametrize(
    "strategy",
    [
        RetrievalStrategy.SQL,
        RetrievalStrategy.TEMPORAL,
        RetrievalStrategy.GRAPH,
    ],
)
def test_unavailable_strategy_without_fallback_is_rejected(
    strategy: RetrievalStrategy,
) -> None:
    retrieval = FakeRetrievalService()
    executor = QueryPlanExecutor(retrieval)

    plan = QueryPlan(
        path=QueryPath.DEEP,
        strategies=(strategy,),
        top_k=8,
        candidate_k=60,
        rerank=True,
        parent_expansion=True,
    )

    access_scope = RetrievalAccessScope(tenant_id=uuid4())

    with pytest.raises(RetrievalExecutionUnavailable):
        executor.execute(
            session=_session(),
            tenant_id=access_scope.tenant_id,
            query="Investigate compliance findings.",
            plan=plan,
            access_scope=access_scope,
        )

    assert retrieval.hybrid_calls == 0
    assert retrieval.full_calls == 0


@pytest.mark.parametrize(
    "strategy",
    [
        RetrievalStrategy.SQL,
        RetrievalStrategy.TEMPORAL,
        RetrievalStrategy.GRAPH,
    ],
)
def test_degraded_execution_rejects_cross_tenant_access(
    strategy: RetrievalStrategy,
) -> None:
    retrieval = FakeRetrievalService()
    executor = QueryPlanExecutor(retrieval)

    plan = QueryPlan(
        path=QueryPath.DEEP,
        strategies=(strategy, RetrievalStrategy.HYBRID),
        top_k=8,
        candidate_k=60,
        rerank=True,
        parent_expansion=True,
    )

    with pytest.raises(ValueError, match="tenant"):
        executor.execute(
            session=_session(),
            tenant_id=uuid4(),
            query="Investigate restricted compliance findings.",
            plan=plan,
            access_scope=RetrievalAccessScope(tenant_id=uuid4()),
        )

    assert retrieval.hybrid_calls == 0
    assert retrieval.full_calls == 0
