from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from sentineliq.evidence.model_authorization import (
    build_model_execution_authorizer,
)
from sentineliq.retrieval.access import (
    RetrievalAccessScope,
    historical_snapshot,
)

TENANT_ID = uuid4()

DOCUMENT_ID = uuid4()

UNAUTHORIZED_DOCUMENT_ID = uuid4()

AS_OF = datetime(
    2024,
    6,
    1,
    tzinfo=timezone.utc,
)


def make_authorizer():
    return build_model_execution_authorizer(
        generation_model="generation-model",
        embedding_model="embedding-model",
        jev_model="jev-model",
        allow_internal_external_processing=True,
    )


def make_scope() -> RetrievalAccessScope:
    return RetrievalAccessScope(
        tenant_id=TENANT_ID,
        allowed_classifications=frozenset({"public", "internal"}),
        allowed_document_ids=frozenset({DOCUMENT_ID}),
        policies_resolved=True,
        snapshot=historical_snapshot(AS_OF),
    )


@pytest.mark.parametrize(
    ("provider", "model"),
    [
        ("openai", "generation-model"),
        ("openai", "embedding-model"),
        ("jev", "jev-model"),
    ],
)
def test_snapshot_preserved_for_authorized_models(
    provider,
    model,
):
    session = Mock()

    session.scalars.return_value.all.return_value = [DOCUMENT_ID]

    scope = make_scope()

    restricted = make_authorizer().restrict_scope(
        session=session,
        tenant_id=TENANT_ID,
        access_scope=scope,
        provider=provider,
        model=model,
    )

    assert restricted.snapshot is scope.snapshot

    assert restricted.snapshot.as_of == AS_OF

    assert restricted.allowed_document_ids == (scope.allowed_document_ids)

    assert restricted.policies_resolved


def test_snapshot_preserved_when_provider_denied():
    session = Mock()

    scope = make_scope()

    restricted = make_authorizer().restrict_scope(
        session=session,
        tenant_id=TENANT_ID,
        access_scope=scope,
        provider="unauthorized-provider",
        model="generation-model",
    )

    assert restricted.snapshot is scope.snapshot

    assert restricted.allowed_document_ids == frozenset()

    session.scalars.assert_not_called()


def test_snapshot_preserved_when_no_documents_returned():
    session = Mock()

    session.scalars.return_value.all.return_value = []

    scope = make_scope()

    restricted = make_authorizer().restrict_scope(
        session=session,
        tenant_id=TENANT_ID,
        access_scope=scope,
        provider="openai",
        model="generation-model",
    )

    assert restricted.snapshot is scope.snapshot

    assert restricted.allowed_document_ids == frozenset()


def test_snapshot_preserved_during_sequential_authorization():
    session = Mock()

    session.scalars.return_value.all.return_value = [DOCUMENT_ID]

    authorizer = make_authorizer()

    original_scope = make_scope()

    scope = original_scope

    for provider, model in [
        ("openai", "generation-model"),
        ("openai", "embedding-model"),
        ("jev", "jev-model"),
    ]:
        scope = authorizer.restrict_scope(
            session=session,
            tenant_id=TENANT_ID,
            access_scope=scope,
            provider=provider,
            model=model,
        )

        assert scope.snapshot is original_scope.snapshot

        assert scope.snapshot.as_of == AS_OF

    assert session.scalars.call_count == 3


def test_snapshot_preserved_without_expanding_access():
    session = Mock()

    session.scalars.return_value.all.return_value = [
        DOCUMENT_ID,
        UNAUTHORIZED_DOCUMENT_ID,
    ]

    scope = make_scope()

    restricted = make_authorizer().restrict_scope(
        session=session,
        tenant_id=TENANT_ID,
        access_scope=scope,
        provider="openai",
        model="generation-model",
    )

    assert restricted.snapshot is scope.snapshot

    assert restricted.allowed_document_ids == frozenset({DOCUMENT_ID})

    assert UNAUTHORIZED_DOCUMENT_ID not in restricted.allowed_document_ids


def test_default_current_snapshot_preserved():
    session = Mock()

    session.scalars.return_value.all.return_value = [DOCUMENT_ID]

    scope = RetrievalAccessScope(
        tenant_id=TENANT_ID,
        allowed_classifications=frozenset({"public"}),
        allowed_document_ids=frozenset({DOCUMENT_ID}),
        policies_resolved=True,
    )

    restricted = make_authorizer().restrict_scope(
        session=session,
        tenant_id=TENANT_ID,
        access_scope=scope,
        provider="openai",
        model="generation-model",
    )

    assert restricted.snapshot is scope.snapshot

    assert restricted.snapshot.as_of is None
