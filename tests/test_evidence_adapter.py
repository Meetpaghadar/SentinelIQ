from uuid import uuid4

import pytest

from sentineliq.contracts.query import RetrievalStrategy
from sentineliq.evidence import (
    EvidenceAdapter,
    EvidenceAuthorizationError,
)
from sentineliq.retrieval.access import RetrievalAccessScope
from sentineliq.retrieval.models import RetrievalResult


def _result() -> RetrievalResult:
    return RetrievalResult(
        chunk_id=uuid4(),
        document_id=uuid4(),
        document_title="Security Policy",
        document_version_id=uuid4(),
        version_number=1,
        page_number=3,
        content="All employees must use MFA.",
        similarity=0.82,
        dense_score=0.82,
        sparse_score=4.5,
        fusion_score=0.032,
        retrieval_method="dense+bm25",
        rerank_score=0.91,
    )


def _scope(
    tenant_id,
    *results: RetrievalResult,
) -> RetrievalAccessScope:
    return RetrievalAccessScope(
        tenant_id=tenant_id,
        allowed_classifications=frozenset({"internal"}),
        allowed_document_ids=frozenset(result.document_id for result in results),
        policies_resolved=True,
    )


def test_adapter_constructs_canonical_evidence() -> None:
    result = _result()
    tenant_id = uuid4()

    evidence = EvidenceAdapter().build(
        results=[result],
        tenant_id=tenant_id,
        access_scope=_scope(
            tenant_id,
            result,
        ),
    )

    assert len(evidence) == 1

    item = evidence[0]

    assert item.tenant_id == tenant_id
    assert item.document_id == result.document_id
    assert item.version_id == result.document_version_id
    assert item.chunk_id == result.chunk_id
    assert item.parent_id is None

    assert item.excerpt == result.content
    assert item.page_number == 3
    assert item.source_location == "page:3"

    assert item.retrieval_method is (RetrievalStrategy.HYBRID)

    assert item.authorization_verified is True
    assert item.relevance == 0.91

    assert item.authority is None
    assert item.freshness is None
    assert item.applicability is None

    assert item.provenance["rerank_score"] == 0.91
    assert item.provenance["sparse_score"] == 4.5
    assert item.provenance["document_title"] == ("Security Policy")


def test_adapter_preserves_parent_child_provenance() -> None:
    child_id = uuid4()
    parent_id = uuid4()

    result = _result().with_updates(
        chunk_id=parent_id,
        child_chunk_id=child_id,
        retrieval_method="dense+bm25+parent",
    )

    tenant_id = uuid4()

    item = EvidenceAdapter().build(
        results=[result],
        tenant_id=tenant_id,
        access_scope=_scope(
            tenant_id,
            result,
        ),
    )[0]

    assert item.chunk_id == child_id
    assert item.parent_id == parent_id

    assert item.relevance is None

    assert item.provenance["rerank_score"] == 0.91

    assert item.provenance["rerank_score_scope"] == ("child_chunk")

    assert item.provenance["parent_expanded"] is True


def test_adapter_rejects_tenant_mismatch() -> None:
    result = _result()

    with pytest.raises(
        EvidenceAuthorizationError,
        match="tenant mismatch",
    ):
        EvidenceAdapter().build(
            results=[result],
            tenant_id=uuid4(),
            access_scope=_scope(
                uuid4(),
                result,
            ),
        )


def test_adapter_rejects_unauthorized_document() -> None:
    authorized = _result()
    unauthorized = _result()

    tenant_id = uuid4()

    with pytest.raises(
        EvidenceAuthorizationError,
        match="outside the authorized scope",
    ):
        EvidenceAdapter().build(
            results=[
                authorized,
                unauthorized,
            ],
            tenant_id=tenant_id,
            access_scope=_scope(
                tenant_id,
                authorized,
            ),
        )


def test_adapter_rejects_unresolved_policies() -> None:
    result = _result()
    tenant_id = uuid4()

    scope = RetrievalAccessScope(
        tenant_id=tenant_id,
        allowed_document_ids=frozenset({result.document_id}),
        policies_resolved=False,
    )

    with pytest.raises(
        EvidenceAuthorizationError,
        match="resolved access policies",
    ):
        EvidenceAdapter().build(
            results=[result],
            tenant_id=tenant_id,
            access_scope=scope,
        )


def test_adapter_rejects_missing_allowlist() -> None:
    tenant_id = uuid4()

    scope = RetrievalAccessScope(
        tenant_id=tenant_id,
        allowed_document_ids=None,
        policies_resolved=True,
    )

    with pytest.raises(
        EvidenceAuthorizationError,
        match="explicit document allowlist",
    ):
        EvidenceAdapter().build(
            results=[_result()],
            tenant_id=tenant_id,
            access_scope=scope,
        )


def test_adapter_removes_duplicate_evidence() -> None:
    result = _result()
    tenant_id = uuid4()

    items = EvidenceAdapter().build(
        results=[result, result, result],
        tenant_id=tenant_id,
        access_scope=_scope(
            tenant_id,
            result,
        ),
    )

    assert len(items) == 1


def test_adapter_ignores_empty_passages() -> None:
    result = _result().with_updates(
        content="   ",
    )

    tenant_id = uuid4()

    items = EvidenceAdapter().build(
        results=[result],
        tenant_id=tenant_id,
        access_scope=_scope(
            tenant_id,
            result,
        ),
    )

    assert items == ()


def test_adapter_handles_empty_results() -> None:
    tenant_id = uuid4()

    items = EvidenceAdapter().build(
        results=[],
        tenant_id=tenant_id,
        access_scope=_scope(
            tenant_id,
        ),
    )

    assert items == ()


@pytest.mark.parametrize(
    "score",
    [
        None,
        -0.1,
        1.1,
        float("nan"),
        float("inf"),
    ],
)
def test_adapter_does_not_fabricate_relevance(
    score: float | None,
) -> None:
    result = _result().with_updates(
        rerank_score=score,
    )

    tenant_id = uuid4()

    item = EvidenceAdapter().build(
        results=[result],
        tenant_id=tenant_id,
        access_scope=_scope(
            tenant_id,
            result,
        ),
    )[0]

    assert item.relevance is None
    assert item.provenance["rerank_score"] is None


@pytest.mark.parametrize(
    ("method", "expected"),
    [
        ("dense", RetrievalStrategy.DENSE),
        ("bm25", RetrievalStrategy.SPARSE),
        ("sparse", RetrievalStrategy.SPARSE),
        ("dense+bm25", RetrievalStrategy.HYBRID),
        ("dense+bm25+parent", RetrievalStrategy.HYBRID),
        ("hybrid", RetrievalStrategy.HYBRID),
        ("rrf", RetrievalStrategy.HYBRID),
    ],
)
def test_adapter_maps_retrieval_strategy(
    method: str,
    expected: RetrievalStrategy,
) -> None:
    result = _result().with_updates(
        retrieval_method=method,
    )

    tenant_id = uuid4()

    item = EvidenceAdapter().build(
        results=[result],
        tenant_id=tenant_id,
        access_scope=_scope(
            tenant_id,
            result,
        ),
    )[0]

    assert item.retrieval_method is expected


def test_adapter_rejects_unknown_retrieval_method() -> None:
    result = _result().with_updates(
        retrieval_method="unknown",
    )

    tenant_id = uuid4()

    with pytest.raises(
        ValueError,
        match="Unsupported evidence retrieval method",
    ):
        EvidenceAdapter().build(
            results=[result],
            tenant_id=tenant_id,
            access_scope=_scope(
                tenant_id,
                result,
            ),
        )


def test_evidence_identity_is_stable() -> None:
    result = _result()
    tenant_id = uuid4()
    scope = _scope(tenant_id, result)

    adapter = EvidenceAdapter()

    first = adapter.build(
        results=[result],
        tenant_id=tenant_id,
        access_scope=scope,
    )

    second = adapter.build(
        results=[result],
        tenant_id=tenant_id,
        access_scope=scope,
    )

    assert first[0].evidence_id == second[0].evidence_id
