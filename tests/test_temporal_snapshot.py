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
)

START = datetime(2024, 1, 1, tzinfo=timezone.utc)

END = datetime(2025, 1, 1, tzinfo=timezone.utc)

HISTORICAL_STATUSES = frozenset(
    {
        KnowledgeStatus.ACTIVE,
        KnowledgeStatus.SUPERSEDED,
        KnowledgeStatus.EXPIRED,
    }
)


def compile_snapshot(
    snapshot: KnowledgeSnapshot,
) -> tuple[str, list[object]]:
    scope = RetrievalAccessScope(
        tenant_id=uuid4(),
        snapshot=snapshot,
    )

    predicates = build_version_predicates(scope)

    sql = []
    values = []

    for predicate in predicates:
        compiled = predicate.compile()

        sql.append(str(compiled))
        values.extend(compiled.params.values())

    return " ".join(sql), values


def test_period_snapshot():
    snapshot = KnowledgeSnapshot(
        period_start=START,
        period_end=END,
        statuses=HISTORICAL_STATUSES,
    )

    assert snapshot.period_start == START
    assert snapshot.period_end == END


def test_period_overlap_predicates():
    sql, values = compile_snapshot(
        KnowledgeSnapshot(
            period_start=START,
            period_end=END,
            statuses=HISTORICAL_STATUSES,
        )
    )

    assert "effective_from <" in sql
    assert "effective_until >" in sql

    assert START in values
    assert END in values


def test_period_requires_both_boundaries():
    with pytest.raises(ValueError):
        KnowledgeSnapshot(
            period_start=START,
        )


def test_reversed_period_rejected():
    with pytest.raises(ValueError):
        KnowledgeSnapshot(
            period_start=END,
            period_end=START,
        )


def test_empty_period_rejected():
    with pytest.raises(ValueError):
        KnowledgeSnapshot(
            period_start=START,
            period_end=START,
        )


def test_naive_period_rejected():
    with pytest.raises(ValueError):
        KnowledgeSnapshot(
            period_start=datetime(2024, 1, 1),
            period_end=END,
        )


def test_mixed_snapshot_selectors_rejected():
    with pytest.raises(ValueError):
        KnowledgeSnapshot(
            as_of=START,
            period_start=START,
            period_end=END,
        )


def test_period_and_version_selection_rejected():
    with pytest.raises(ValueError):
        KnowledgeSnapshot(
            period_start=START,
            period_end=END,
            version_numbers=frozenset({1}),
        )


def test_explicit_version_snapshot():
    sql, values = compile_snapshot(
        KnowledgeSnapshot(
            version_numbers=frozenset({2}),
            statuses=HISTORICAL_STATUSES,
        )
    )

    assert "version_number IN" in sql
    assert [2] in values


def test_multiple_explicit_versions():
    _, values = compile_snapshot(
        KnowledgeSnapshot(
            version_numbers=frozenset({1, 3}),
            statuses=HISTORICAL_STATUSES,
        )
    )

    assert [1, 3] in values


@pytest.mark.parametrize(
    "number",
    [0, -1, True],
)
def test_invalid_version_number(number):
    with pytest.raises(ValueError):
        KnowledgeSnapshot(
            version_numbers=frozenset({number}),
        )


def test_revoked_version_selection_denied():
    sql, _ = compile_snapshot(
        KnowledgeSnapshot(
            version_numbers=frozenset({1}),
            statuses=frozenset({KnowledgeStatus.REVOKED}),
        )
    )

    assert "document_versions.id IS NULL" in sql


def test_period_excludes_unsafe_statuses():
    _, values = compile_snapshot(
        KnowledgeSnapshot(
            period_start=START,
            period_end=END,
            statuses=frozenset(KnowledgeStatus),
        )
    )

    statuses = [value for value in values if isinstance(value, list)]

    assert statuses == [["active", "expired", "superseded"]]


def test_explicit_version_excludes_future_effective():
    sql, _ = compile_snapshot(
        KnowledgeSnapshot(
            version_numbers=frozenset({4}),
            statuses=HISTORICAL_STATUSES,
        )
    )

    assert "effective_from <= now()" in sql
