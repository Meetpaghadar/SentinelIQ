from dataclasses import replace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from sentineliq.querying.version_resolver import (
    DocumentVersionResolver,
    VersionResolutionError,
)
from sentineliq.retrieval.access import (
    RetrievalAccessScope,
)

TENANT_ID = uuid4()

DOCUMENT_ID = uuid4()

SECOND_DOCUMENT_ID = uuid4()

TITLE = "Payment Gateway Access Control Policy"


def make_scope() -> RetrievalAccessScope:
    return RetrievalAccessScope(
        tenant_id=TENANT_ID,
        allowed_classifications=frozenset({"public"}),
        allowed_document_ids=frozenset(
            {
                DOCUMENT_ID,
                SECOND_DOCUMENT_ID,
            }
        ),
        policies_resolved=True,
    )


def make_session():
    session = Mock()

    session.execute.return_value.all.return_value = [
        (DOCUMENT_ID, TITLE),
        (
            SECOND_DOCUMENT_ID,
            "Employee Security Policy",
        ),
    ]

    return session


def resolve(
    session,
    query,
    versions=(2,),
    previous=False,
    scope=None,
):
    return DocumentVersionResolver().resolve(
        session=session,
        tenant_id=TENANT_ID,
        query=query,
        access_scope=scope or make_scope(),
        version_numbers=versions,
        previous=previous,
    )


def test_resolve_explicit_version():
    session = make_session()

    result = resolve(
        session,
        f"Show version 2 of the {TITLE}",
    )

    assert result.document_id == DOCUMENT_ID

    assert result.document_title == TITLE

    assert result.version_numbers == (2,)


def test_resolve_version_comparison():
    result = resolve(
        make_session(),
        f"Compare version 1 and version 3 of {TITLE}",
        versions=(1, 3),
    )

    assert result.document_id == DOCUMENT_ID

    assert result.version_numbers == (1, 3)


def test_case_insensitive_document_identity():
    result = resolve(
        make_session(),
        f"Show version 2 of {TITLE.upper()}",
    )

    assert result.document_id == DOCUMENT_ID


def test_missing_document_identity():
    with pytest.raises(VersionResolutionError):
        resolve(
            make_session(),
            "Show version 2",
        )


def test_ambiguous_document_identity():
    with pytest.raises(VersionResolutionError):
        resolve(
            make_session(),
            f"Compare {TITLE} and Employee Security Policy",
        )


def test_duplicate_document_titles_are_ambiguous():
    session = make_session()

    session.execute.return_value.all.return_value = [
        (DOCUMENT_ID, TITLE),
        (SECOND_DOCUMENT_ID, TITLE),
    ]

    with pytest.raises(VersionResolutionError):
        resolve(
            session,
            f"Show version 2 of {TITLE}",
        )


def test_cross_tenant_scope_rejected():
    session = make_session()

    scope = replace(
        make_scope(),
        tenant_id=uuid4(),
    )

    with pytest.raises(PermissionError):
        resolve(
            session,
            TITLE,
            scope=scope,
        )

    session.execute.assert_not_called()


def test_unresolved_access_policy_rejected():
    session = make_session()

    scope = replace(
        make_scope(),
        policies_resolved=False,
    )

    with pytest.raises(PermissionError):
        resolve(
            session,
            TITLE,
            scope=scope,
        )

    session.execute.assert_not_called()


def test_missing_allowlist_rejected():
    session = make_session()

    scope = replace(
        make_scope(),
        allowed_document_ids=None,
    )

    with pytest.raises(PermissionError):
        resolve(
            session,
            TITLE,
            scope=scope,
        )

    session.execute.assert_not_called()


def test_empty_allowlist_rejected():
    session = make_session()

    scope = replace(
        make_scope(),
        allowed_document_ids=frozenset(),
    )

    with pytest.raises(VersionResolutionError):
        resolve(
            session,
            TITLE,
            scope=scope,
        )

    session.execute.assert_not_called()


def test_unauthorized_document_result_rejected():
    session = make_session()

    session.execute.return_value.all.return_value = [
        (uuid4(), TITLE),
    ]

    with pytest.raises(PermissionError):
        resolve(
            session,
            TITLE,
        )


def test_resolve_previous_version():
    session = make_session()

    current = Mock()

    current.version_number = 3

    current.parent_version_id = uuid4()

    predecessor = Mock()

    predecessor.version_number = 2

    session.scalars.return_value.all.return_value = [current]

    session.scalar.return_value = predecessor

    result = resolve(
        session,
        f"What was the previous {TITLE}?",
        versions=(),
        previous=True,
    )

    assert result.version_numbers == (2,)


def test_previous_version_does_not_exist():
    session = make_session()

    current = Mock()

    current.parent_version_id = None

    session.scalars.return_value.all.return_value = [current]

    with pytest.raises(VersionResolutionError):
        resolve(
            session,
            f"What was the previous {TITLE}?",
            versions=(),
            previous=True,
        )

    session.scalar.assert_not_called()


def test_ineligible_predecessor_not_returned():
    session = make_session()

    current = Mock()

    current.version_number = 3

    current.parent_version_id = uuid4()

    session.scalars.return_value.all.return_value = [current]

    session.scalar.return_value = None

    with pytest.raises(VersionResolutionError):
        resolve(
            session,
            f"What was the previous {TITLE}?",
            versions=(),
            previous=True,
        )


def test_overlapping_current_versions_rejected():
    session = make_session()

    session.scalars.return_value.all.return_value = [
        Mock(),
        Mock(),
    ]

    with pytest.raises(VersionResolutionError):
        resolve(
            session,
            f"What was the previous {TITLE}?",
            versions=(),
            previous=True,
        )

    session.scalar.assert_not_called()


@pytest.mark.parametrize(
    "versions",
    [
        (0,),
        (-1,),
        (True,),
        (1, 2, 3),
    ],
)
def test_invalid_versions(versions):
    session = make_session()

    with pytest.raises(ValueError):
        resolve(
            session,
            TITLE,
            versions=versions,
        )

    session.execute.assert_not_called()


def test_previous_and_explicit_versions_rejected():
    session = make_session()

    with pytest.raises(ValueError):
        resolve(
            session,
            TITLE,
            versions=(2,),
            previous=True,
        )

    session.execute.assert_not_called()


def test_missing_version_selection():
    session = make_session()

    with pytest.raises(ValueError):
        resolve(
            session,
            TITLE,
            versions=(),
        )

    session.execute.assert_not_called()
