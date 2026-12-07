from datetime import datetime, timezone
from uuid import uuid4

import pytest

from sentineliq.contracts.knowledge import (
    KnowledgeSnapshot,
    KnowledgeStatus,
)
from sentineliq.retrieval.access import (
    RetrievalAccessScope,
    build_version_predicates,
    historical_snapshot,
)

TENANT_ID = uuid4()

AS_OF = datetime(
    2024,
    6,
    1,
    tzinfo=timezone.utc,
)


def make_scope(
    snapshot: KnowledgeSnapshot | None = None,
) -> RetrievalAccessScope:
    return RetrievalAccessScope(
        tenant_id=TENANT_ID,
        allowed_document_ids=frozenset({uuid4()}),
        policies_resolved=True,
        snapshot=snapshot or KnowledgeSnapshot(),
    )


def compiled_predicates(
    scope: RetrievalAccessScope,
) -> tuple[str, list[object]]:
    predicates = build_version_predicates(scope)

    sql = []

    values = []

    for predicate in predicates:
        compiled = predicate.compile()

        sql.append(str(compiled))

        values.extend(compiled.params.values())

    return " ".join(sql), values


def test_default_snapshot_is_current_active():
    scope = make_scope()

    assert scope.snapshot.as_of is None

    assert scope.snapshot.statuses == frozenset({KnowledgeStatus.ACTIVE})


def test_historical_snapshot_statuses():
    snapshot = historical_snapshot(AS_OF)

    assert snapshot.as_of == AS_OF

    assert snapshot.statuses == frozenset(
        {
            KnowledgeStatus.ACTIVE,
            KnowledgeStatus.SUPERSEDED,
            KnowledgeStatus.EXPIRED,
        }
    )


def test_naive_historical_datetime_rejected():
    with pytest.raises(ValueError):
        historical_snapshot(datetime(2024, 6, 1))


def test_direct_naive_snapshot_rejected():
    scope = make_scope(KnowledgeSnapshot(as_of=datetime(2024, 6, 1)))

    with pytest.raises(ValueError):
        build_version_predicates(scope)


def test_current_snapshot_uses_current_time():
    sql, _ = compiled_predicates(make_scope())

    assert "now()" in sql

    assert "effective_from" in sql

    assert "effective_until" in sql


def test_current_snapshot_preserves_undated_documents():
    sql, _ = compiled_predicates(make_scope())

    assert "document_versions.effective_from IS NULL" in sql


def test_historical_snapshot_uses_requested_time():
    sql, values = compiled_predicates(make_scope(historical_snapshot(AS_OF)))

    assert AS_OF in values

    assert "now()" not in sql


def test_historical_snapshot_requires_known_start():
    sql, _ = compiled_predicates(make_scope(historical_snapshot(AS_OF)))

    assert "document_versions.effective_from IS NOT NULL" in sql


def test_historical_snapshot_excludes_invalid_statuses():
    scope = make_scope(
        KnowledgeSnapshot(
            as_of=AS_OF,
            statuses=frozenset(KnowledgeStatus),
        )
    )

    _, values = compiled_predicates(scope)

    status_values = [value for value in values if isinstance(value, list)]

    assert len(status_values) == 1

    assert set(status_values[0]) == {
        "active",
        "superseded",
        "expired",
    }


@pytest.mark.parametrize(
    "status",
    [
        KnowledgeStatus.REVOKED,
        KnowledgeStatus.DRAFT,
        KnowledgeStatus.ARCHIVED,
    ],
)
def test_disallowed_snapshot_returns_no_rows_predicate(
    status,
):
    scope = make_scope(
        KnowledgeSnapshot(
            as_of=AS_OF,
            statuses=frozenset({status}),
        )
    )

    sql, _ = compiled_predicates(scope)

    assert "document_versions.id IS NULL" in sql


def test_current_snapshot_excludes_superseded():
    scope = make_scope(
        KnowledgeSnapshot(
            statuses=frozenset(
                {
                    KnowledgeStatus.ACTIVE,
                    KnowledgeStatus.SUPERSEDED,
                }
            )
        )
    )

    _, values = compiled_predicates(scope)

    statuses = [value for value in values if isinstance(value, list)]

    assert statuses == [["active"]]


def test_parser_and_embedding_version_filters():
    scope = make_scope(
        KnowledgeSnapshot(
            parser_version="parser-v1",
            embedding_version="embedding-v1",
        )
    )

    sql, values = compiled_predicates(scope)

    assert "parser_version" in sql

    assert "embedding_version" in sql

    assert "parser-v1" in values

    assert "embedding-v1" in values
