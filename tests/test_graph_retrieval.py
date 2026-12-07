from unittest.mock import Mock
from uuid import uuid4

import pytest

from sentineliq.retrieval.access import RetrievalAccessScope
from sentineliq.retrieval.graph import GraphRetriever

TENANT = uuid4()


def make_scope():
    return RetrievalAccessScope(
        tenant_id=TENANT,
        allowed_document_ids=frozenset({uuid4()}),
        policies_resolved=True,
    )


def test_cross_tenant_graph_rejected():
    session = Mock()

    with pytest.raises(PermissionError):
        GraphRetriever().search(
            session=session,
            tenant_id=uuid4(),
            entity="Payment Gateway",
            access_scope=make_scope(),
        )

    session.execute.assert_not_called()


def test_unresolved_scope_rejected():
    session = Mock()

    with pytest.raises(PermissionError):
        GraphRetriever().search(
            session=session,
            tenant_id=TENANT,
            entity="Payment Gateway",
            access_scope=RetrievalAccessScope(
                tenant_id=TENANT,
            ),
        )

    session.execute.assert_not_called()


def test_empty_allowlist_returns_no_graph():
    session = Mock()

    results = GraphRetriever().search(
        session=session,
        tenant_id=TENANT,
        entity="Payment Gateway",
        access_scope=RetrievalAccessScope(
            tenant_id=TENANT,
            allowed_document_ids=frozenset(),
            policies_resolved=True,
        ),
    )

    assert results == []

    session.execute.assert_not_called()


@pytest.mark.parametrize("depth", [0, 4, 100])
def test_unbounded_depth_rejected(depth):
    with pytest.raises(ValueError):
        GraphRetriever().search(
            session=Mock(),
            tenant_id=TENANT,
            entity="Payment Gateway",
            access_scope=make_scope(),
            max_depth=depth,
        )


@pytest.mark.parametrize("limit", [0, 51, 1000])
def test_unbounded_results_rejected(limit):
    with pytest.raises(ValueError):
        GraphRetriever().search(
            session=Mock(),
            tenant_id=TENANT,
            entity="Payment Gateway",
            access_scope=make_scope(),
            limit=limit,
        )
