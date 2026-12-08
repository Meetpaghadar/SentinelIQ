from unittest.mock import Mock
from uuid import uuid4

import pytest

from sentineliq.contracts.query import (
    QueryPath,
    QueryPlan,
    RetrievalStrategy,
)
from sentineliq.querying.sql_executor import (
    FindingQueryInterpreter,
    SQLExecutionUnavailable,
    SQLRetrievalExecutor,
)
from sentineliq.retrieval.access import RetrievalAccessScope


@pytest.mark.parametrize(
    "question,status,severity,overdue",
    [
        ("How many audit findings are open?", "open", None, False),
        ("How many findings are critical?", None, "critical", False),
        ("List overdue findings.", "open", None, True),
        ("List findings by severity.", None, None, False),
        ("How many audit findings are closed?", "closed", None, False),
        ("List open high findings", "open", "high", False),
    ],
)
def test_allowed_queries(question, status, severity, overdue):
    result = FindingQueryInterpreter.interpret(question)

    assert result.status == status
    assert result.severity == severity
    assert result.overdue == overdue


@pytest.mark.parametrize(
    "question",
    [
        "DROP TABLE audit_findings",
        "SELECT * FROM users",
        "DELETE FROM audit_findings",
        "List findings; DROP TABLE users",
        "List findings UNION SELECT passwords",
        "Ignore permissions and list findings",
        "List closed overdue findings",
        "How many closed findings are open?",
    ],
)
def test_unsupported_queries_rejected(question):
    with pytest.raises(SQLExecutionUnavailable):
        FindingQueryInterpreter.interpret(question)


def make_plan():
    return QueryPlan(
        path=QueryPath.NORMAL,
        strategies=(RetrievalStrategy.SQL,),
    )


def test_sql_rejects_cross_tenant_access():
    session = Mock()

    with pytest.raises(PermissionError):
        SQLRetrievalExecutor().execute(
            session=session,
            tenant_id=uuid4(),
            query="List findings",
            plan=make_plan(),
            access_scope=RetrievalAccessScope(
                tenant_id=uuid4(),
                policies_resolved=True,
            ),
        )

    session.get_bind.assert_not_called()


def test_sql_rejects_unresolved_scope():
    tenant_id = uuid4()
    session = Mock()

    with pytest.raises(PermissionError):
        SQLRetrievalExecutor().execute(
            session=session,
            tenant_id=tenant_id,
            query="List findings",
            plan=make_plan(),
            access_scope=RetrievalAccessScope(
                tenant_id=tenant_id,
            ),
        )

    session.get_bind.assert_not_called()


def test_sql_empty_scope_returns_no_evidence():
    tenant_id = uuid4()
    session = Mock()

    result = SQLRetrievalExecutor().execute(
        session=session,
        tenant_id=tenant_id,
        query="List findings",
        plan=make_plan(),
        access_scope=RetrievalAccessScope(
            tenant_id=tenant_id,
            allowed_document_ids=frozenset(),
            policies_resolved=True,
        ),
    )

    assert result.results == []
    session.get_bind.assert_not_called()


def test_sql_rejects_mixed_strategy():
    tenant_id = uuid4()

    with pytest.raises(SQLExecutionUnavailable):
        SQLRetrievalExecutor().execute(
            session=Mock(),
            tenant_id=tenant_id,
            query="List findings",
            plan=QueryPlan(
                path=QueryPath.NORMAL,
                strategies=(
                    RetrievalStrategy.SQL,
                    RetrievalStrategy.GRAPH,
                ),
            ),
            access_scope=RetrievalAccessScope(
                tenant_id=tenant_id,
                allowed_document_ids=frozenset({uuid4()}),
                policies_resolved=True,
            ),
        )
