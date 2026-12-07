from dataclasses import replace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from sentineliq.contracts.query import (
    QueryPath,
    QueryPlan,
    RetrievalStrategy,
)
from sentineliq.querying.executor import (
    PlannedRetrievalExecution,
)
from sentineliq.querying.temporal_executor import (
    TemporalExecutionUnavailable,
    TemporalRetrievalExecutor,
)
from sentineliq.retrieval.access import (
    RetrievalAccessScope,
)
from sentineliq.retrieval.models import RetrievalResult

TENANT_ID = uuid4()

DOCUMENT_ID = uuid4()

OTHER_DOCUMENT_ID = uuid4()

TITLE = "Payment Gateway Access Control Policy"


def make_scope() -> RetrievalAccessScope:
    return RetrievalAccessScope(
        tenant_id=TENANT_ID,
        allowed_classifications=frozenset({"public"}),
        allowed_document_ids=frozenset(
            {
                DOCUMENT_ID,
                OTHER_DOCUMENT_ID,
            }
        ),
        policies_resolved=True,
    )


def make_plan() -> QueryPlan:
    return QueryPlan(
        path=QueryPath.DEEP,
        strategies=(
            RetrievalStrategy.TEMPORAL,
            RetrievalStrategy.HYBRID,
        ),
        top_k=5,
        candidate_k=41,
        rerank=True,
        parent_expansion=True,
    )


def make_result(
    version: int,
) -> RetrievalResult:
    return RetrievalResult(
        chunk_id=uuid4(),
        document_id=DOCUMENT_ID,
        document_title=TITLE,
        document_version_id=uuid4(),
        version_number=version,
        page_number=1,
        content=f"Policy version {version}",
        similarity=0.9,
        retrieval_method="hybrid",
    )


def make_execution(
    *results: RetrievalResult,
) -> PlannedRetrievalExecution:
    return PlannedRetrievalExecution(
        results=list(results),
        requested_path=QueryPath.NORMAL,
        executed_path=QueryPath.NORMAL,
        requested_strategies=(RetrievalStrategy.HYBRID,),
    )


def make_session():
    session = Mock()

    session.execute.return_value.all.return_value = [
        (DOCUMENT_ID, TITLE),
        (
            OTHER_DOCUMENT_ID,
            "Employee Security Policy",
        ),
    ]

    return session


def make_executor(*executions):
    backend = Mock()
    backend.execute.side_effect = list(executions)

    return TemporalRetrievalExecutor(backend), backend


def execute(
    executor,
    query,
    session=None,
):
    return executor.execute(
        session=session or make_session(),
        tenant_id=TENANT_ID,
        query=query,
        plan=make_plan(),
        access_scope=make_scope(),
    )


def test_explicit_version_retrieval():
    executor, backend = make_executor(make_execution(make_result(2)))

    execution = execute(
        executor,
        f"Show version 2 of {TITLE}",
    )

    assert len(execution.results) == 1

    assert execution.results[0].version_number == 2

    scope = backend.execute.call_args.kwargs["access_scope"]

    assert scope.snapshot.version_numbers == frozenset({2})

    assert scope.allowed_document_ids == frozenset({DOCUMENT_ID})


def test_version_comparison():
    executor, backend = make_executor(
        make_execution(make_result(1)),
        make_execution(make_result(3)),
    )

    execution = execute(
        executor,
        f"Compare version 1 and version 3 of {TITLE}",
    )

    assert [item.version_number for item in execution.results] == [1, 3]

    calls = backend.execute.call_args_list

    assert calls[0].kwargs["access_scope"].snapshot.version_numbers == frozenset({1})

    assert calls[1].kwargs["access_scope"].snapshot.version_numbers == frozenset({3})

    for call in calls:
        assert call.kwargs["access_scope"].allowed_document_ids == frozenset({DOCUMENT_ID})


def test_previous_version_retrieval():
    session = make_session()

    current = Mock()
    current.version_number = 3
    current.parent_version_id = uuid4()

    previous = Mock()
    previous.version_number = 2

    session.scalars.return_value.all.return_value = [current]

    session.scalar.return_value = previous

    executor, backend = make_executor(make_execution(make_result(2)))

    execution = execute(
        executor,
        f"What was the previous {TITLE}?",
        session=session,
    )

    assert execution.results[0].version_number == 2

    scope = backend.execute.call_args.kwargs["access_scope"]

    assert scope.snapshot.version_numbers == frozenset({2})


def test_missing_version_fails_closed():
    executor, backend = make_executor(make_execution())

    result = execute(
        executor,
        f"Show version 9 of {TITLE}",
    )

    assert result.results == []
    assert result.degraded

    backend.execute.assert_called_once()


def test_incomplete_version_comparison_fails_closed():
    executor, backend = make_executor(
        make_execution(make_result(1)),
        make_execution(),
    )

    result = execute(
        executor,
        f"Compare version 1 and version 9 of {TITLE}",
    )

    assert result.results == []
    assert result.degraded

    assert backend.execute.call_count == 2


def test_ambiguous_document_version_request():
    executor, backend = make_executor()

    with pytest.raises(TemporalExecutionUnavailable):
        execute(
            executor,
            "Show version 2",
        )

    backend.execute.assert_not_called()


def test_wrong_version_rejected():
    executor, _ = make_executor(make_execution(make_result(3)))

    with pytest.raises(
        TemporalExecutionUnavailable,
        match="Retrieved version does not match",
    ):
        execute(
            executor,
            f"Show version 2 of {TITLE}",
        )


def test_other_authorized_document_cannot_be_returned():
    other = replace(
        make_result(2),
        document_id=OTHER_DOCUMENT_ID,
    )

    executor, _ = make_executor(make_execution(other))

    with pytest.raises(PermissionError):
        execute(
            executor,
            f"Show version 2 of {TITLE}",
        )


def test_comparison_preserves_candidate_budget():
    executor, backend = make_executor(
        make_execution(make_result(1)),
        make_execution(make_result(3)),
    )

    execute(
        executor,
        f"Compare version 1 and version 3 of {TITLE}",
    )

    plans = [call.kwargs["plan"] for call in backend.execute.call_args_list]

    assert sum(plan.top_k for plan in plans) == 5

    assert sum(plan.candidate_k for plan in plans) == 41


def test_inconsistent_evidence_identity_rejected():
    first = make_result(1)

    second = replace(
        first,
        content="Inconsistent policy content",
    )

    executor, _ = make_executor(
        make_execution(first),
        make_execution(second),
    )

    with pytest.raises(
        TemporalExecutionUnavailable,
        match="Conflicting content",
    ):
        execute(
            executor,
            "Compare policy in 2024 and 2026",
        )
