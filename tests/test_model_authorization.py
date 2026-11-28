from unittest.mock import Mock
from uuid import uuid4

import pytest

from sentineliq.evidence.model_authorization import (
    ModelAuthorizationError,
    build_model_execution_authorizer,
)
from sentineliq.retrieval.access import RetrievalAccessScope


TENANT_ID = uuid4()
DOCUMENT_ID = uuid4()

GENERATION_MODEL = "gpt-5.4-nano"
EMBEDDING_MODEL = "text-embedding-3-small"
JEV_MODEL = "jev-latest"


def make_authorizer(
    *,
    allow_internal: bool = False,
):
    return build_model_execution_authorizer(
        generation_model=GENERATION_MODEL,
        embedding_model=EMBEDDING_MODEL,
        jev_model=JEV_MODEL,
        allow_internal_external_processing=allow_internal,
    )


def make_scope() -> RetrievalAccessScope:
    return RetrievalAccessScope(
        tenant_id=TENANT_ID,
        allowed_classifications=frozenset(
            {
                "public",
                "internal",
                "confidential",
            }
        ),
        allowed_document_ids=frozenset({DOCUMENT_ID}),
        policies_resolved=True,
    )


@pytest.mark.parametrize(
    ("provider", "model"),
    [
        ("openai", GENERATION_MODEL),
        ("openai", EMBEDDING_MODEL),
        ("jev", JEV_MODEL),
    ],
)
def test_public_processing_allowed(
    provider: str,
    model: str,
) -> None:
    make_authorizer().authorize_classification(
        classification="public",
        provider=provider,
        model=model,
    )


def test_internal_denied_by_default() -> None:
    with pytest.raises(ModelAuthorizationError):
        make_authorizer().authorize_classification(
            classification="internal",
            provider="jev",
            model=JEV_MODEL,
        )


def test_internal_explicit_opt_in() -> None:
    make_authorizer(
        allow_internal=True,
    ).authorize_classification(
        classification="internal",
        provider="jev",
        model=JEV_MODEL,
    )


@pytest.mark.parametrize(
    "classification",
    [
        "confidential",
        "highly_confidential",
        "unknown",
        "",
    ],
)
def test_restricted_classifications_denied(
    classification: str,
) -> None:
    with pytest.raises(ModelAuthorizationError):
        make_authorizer(
            allow_internal=True,
        ).authorize_classification(
            classification=classification,
            provider="openai",
            model=GENERATION_MODEL,
        )


def test_unknown_provider_denied() -> None:
    with pytest.raises(ModelAuthorizationError):
        make_authorizer().authorize_classification(
            classification="public",
            provider="unknown-provider",
            model=GENERATION_MODEL,
        )


def test_unknown_model_denied() -> None:
    with pytest.raises(ModelAuthorizationError):
        make_authorizer().authorize_classification(
            classification="public",
            provider="openai",
            model="unknown-model",
        )


def test_scope_restricted_to_public() -> None:
    session = Mock()

    session.scalars.return_value.all.return_value = [
        DOCUMENT_ID,
    ]

    restricted = make_authorizer().restrict_scope(
        session=session,
        tenant_id=TENANT_ID,
        access_scope=make_scope(),
        provider="jev",
        model=JEV_MODEL,
    )

    assert restricted.allowed_classifications == (frozenset({"public"}))

    assert restricted.allowed_document_ids == (frozenset({DOCUMENT_ID}))

    assert restricted.policies_resolved is True


def test_internal_scope_requires_opt_in() -> None:
    session = Mock()

    session.scalars.return_value.all.return_value = [
        DOCUMENT_ID,
    ]

    restricted = make_authorizer(
        allow_internal=True,
    ).restrict_scope(
        session=session,
        tenant_id=TENANT_ID,
        access_scope=make_scope(),
        provider="openai",
        model=GENERATION_MODEL,
    )

    assert restricted.allowed_classifications == (frozenset({"public", "internal"}))


def test_scope_cannot_expand_document_access() -> None:
    session = Mock()

    session.scalars.return_value.all.return_value = [
        DOCUMENT_ID,
        uuid4(),
    ]

    restricted = make_authorizer().restrict_scope(
        session=session,
        tenant_id=TENANT_ID,
        access_scope=make_scope(),
        provider="jev",
        model=JEV_MODEL,
    )

    assert restricted.allowed_document_ids == (frozenset({DOCUMENT_ID}))


def test_cross_tenant_scope_rejected() -> None:
    session = Mock()

    with pytest.raises(ModelAuthorizationError):
        make_authorizer().restrict_scope(
            session=session,
            tenant_id=uuid4(),
            access_scope=make_scope(),
            provider="jev",
            model=JEV_MODEL,
        )

    session.scalars.assert_not_called()


def test_unresolved_scope_rejected() -> None:
    session = Mock()

    scope = RetrievalAccessScope(
        tenant_id=TENANT_ID,
        policies_resolved=False,
    )

    with pytest.raises(ModelAuthorizationError):
        make_authorizer().restrict_scope(
            session=session,
            tenant_id=TENANT_ID,
            access_scope=scope,
            provider="jev",
            model=JEV_MODEL,
        )

    session.scalars.assert_not_called()


def test_missing_document_allowlist_rejected() -> None:
    session = Mock()

    scope = RetrievalAccessScope(
        tenant_id=TENANT_ID,
        policies_resolved=True,
        allowed_document_ids=None,
    )

    with pytest.raises(ModelAuthorizationError):
        make_authorizer().restrict_scope(
            session=session,
            tenant_id=TENANT_ID,
            access_scope=scope,
            provider="jev",
            model=JEV_MODEL,
        )

    session.scalars.assert_not_called()


def test_unauthorized_provider_returns_empty_scope() -> None:
    session = Mock()

    restricted = make_authorizer().restrict_scope(
        session=session,
        tenant_id=TENANT_ID,
        access_scope=make_scope(),
        provider="unknown-provider",
        model=JEV_MODEL,
    )

    assert restricted.allowed_document_ids == frozenset()
    assert restricted.allowed_classifications == frozenset()

    session.scalars.assert_not_called()


def test_restricted_classification_returns_empty_scope() -> None:
    session = Mock()

    scope = RetrievalAccessScope(
        tenant_id=TENANT_ID,
        policies_resolved=True,
        allowed_classifications=frozenset({"confidential"}),
        allowed_document_ids=frozenset({DOCUMENT_ID}),
    )

    restricted = make_authorizer(
        allow_internal=True,
    ).restrict_scope(
        session=session,
        tenant_id=TENANT_ID,
        access_scope=scope,
        provider="openai",
        model=GENERATION_MODEL,
    )

    assert restricted.allowed_document_ids == frozenset()

    session.scalars.assert_not_called()
