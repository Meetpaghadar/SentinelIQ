from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from sentineliq.contracts.evidence import (
    Evidence,
    TrustState,
)
from sentineliq.contracts.query import RetrievalStrategy
from sentineliq.evidence import (
    EvidenceAuthorizationError,
    EvidenceEngine,
)


def _evidence(
    tenant_id: UUID,
) -> Evidence:
    return Evidence(
        evidence_id=str(uuid4()),
        tenant_id=tenant_id,
        excerpt="All employees must use MFA.",
        retrieval_method=RetrievalStrategy.HYBRID,
        document_id=uuid4(),
        version_id=uuid4(),
        chunk_id=uuid4(),
        relevance=0.91,
        authorization_verified=True,
    )


def test_engine_handles_no_evidence() -> None:
    result = EvidenceEngine().assess(
        tenant_id=uuid4(),
        evidence=[],
    )

    assert result.trust_state is TrustState.NO_EVIDENCE
    assert result.ready_for_verification is False
    assert result.received_count == 0
    assert result.eligible_count == 0
    assert result.evidence == ()
    assert result.reason == "no_evidence_retrieved"


def test_engine_accepts_authorized_evidence() -> None:
    tenant_id = uuid4()
    item = _evidence(tenant_id)

    result = EvidenceEngine().assess(
        tenant_id=tenant_id,
        evidence=[item],
    )

    assert result.received_count == 1
    assert result.eligible_count == 1
    assert result.document_count == 1
    assert result.ready_for_verification is True
    assert result.evidence == (item,)

    # Structural validity is not semantic support.
    assert result.trust_state is None
    assert result.reason is None


def test_engine_rejects_cross_tenant_evidence() -> None:
    with pytest.raises(
        EvidenceAuthorizationError,
        match="tenant mismatch",
    ):
        EvidenceEngine().assess(
            tenant_id=uuid4(),
            evidence=[_evidence(uuid4())],
        )


def test_engine_rejects_unverified_authorization() -> None:
    tenant_id = uuid4()

    item = replace(
        _evidence(tenant_id),
        authorization_verified=False,
    )

    with pytest.raises(
        EvidenceAuthorizationError,
        match="authorization is not verified",
    ):
        EvidenceEngine().assess(
            tenant_id=tenant_id,
            evidence=[item],
        )


def test_engine_rejects_mixed_tenant_batch() -> None:
    tenant_id = uuid4()

    authorized = _evidence(tenant_id)
    unauthorized = _evidence(uuid4())

    with pytest.raises(EvidenceAuthorizationError):
        EvidenceEngine().assess(
            tenant_id=tenant_id,
            evidence=[authorized, unauthorized],
        )


def test_engine_removes_duplicates() -> None:
    tenant_id = uuid4()
    item = _evidence(tenant_id)

    result = EvidenceEngine().assess(
        tenant_id=tenant_id,
        evidence=[item, item, item],
    )

    assert result.received_count == 3
    assert result.eligible_count == 1
    assert result.duplicate_count == 2
    assert result.evidence == (item,)


def test_engine_rejects_conflicting_identity() -> None:
    tenant_id = uuid4()
    original = _evidence(tenant_id)

    modified = replace(
        original,
        excerpt="Employees are exempt from MFA.",
    )

    with pytest.raises(
        ValueError,
        match="Conflicting evidence identity",
    ):
        EvidenceEngine().assess(
            tenant_id=tenant_id,
            evidence=[original, modified],
        )


def test_engine_handles_empty_passages() -> None:
    tenant_id = uuid4()

    item = replace(
        _evidence(tenant_id),
        excerpt="   ",
    )

    result = EvidenceEngine().assess(
        tenant_id=tenant_id,
        evidence=[item],
    )

    assert result.received_count == 1
    assert result.eligible_count == 0
    assert result.empty_count == 1
    assert result.ready_for_verification is False

    assert result.trust_state is (TrustState.INSUFFICIENT_EVIDENCE)

    assert result.reason == "no_usable_evidence"


def test_engine_preserves_nonempty_evidence() -> None:
    tenant_id = uuid4()
    valid = _evidence(tenant_id)

    empty = replace(
        _evidence(tenant_id),
        excerpt="",
    )

    result = EvidenceEngine().assess(
        tenant_id=tenant_id,
        evidence=[valid, empty],
    )

    assert result.received_count == 2
    assert result.eligible_count == 1
    assert result.empty_count == 1
    assert result.evidence == (valid,)
    assert result.ready_for_verification is True


def test_engine_counts_unique_documents() -> None:
    tenant_id = uuid4()
    first = _evidence(tenant_id)

    second = replace(
        _evidence(tenant_id),
        document_id=first.document_id,
        version_id=first.version_id,
    )

    third = _evidence(tenant_id)

    result = EvidenceEngine().assess(
        tenant_id=tenant_id,
        evidence=[first, second, third],
    )

    assert result.eligible_count == 3
    assert result.document_count == 2


@pytest.mark.parametrize(
    "missing_field",
    [
        "document_id",
        "version_id",
        "chunk_id",
    ],
)
def test_engine_requires_document_provenance(
    missing_field: str,
) -> None:
    tenant_id = uuid4()

    item = replace(
        _evidence(tenant_id),
        **{missing_field: None},
    )

    with pytest.raises(
        ValueError,
        match="Document evidence requires",
    ):
        EvidenceEngine().assess(
            tenant_id=tenant_id,
            evidence=[item],
        )


def test_engine_rejects_empty_identity() -> None:
    tenant_id = uuid4()

    item = replace(
        _evidence(tenant_id),
        evidence_id=" ",
    )

    with pytest.raises(
        ValueError,
        match="Evidence identity cannot be empty",
    ):
        EvidenceEngine().assess(
            tenant_id=tenant_id,
            evidence=[item],
        )


@pytest.mark.parametrize(
    "relevance",
    [
        None,
        0.0,
        0.2,
        0.95,
        1.0,
    ],
)
def test_engine_does_not_infer_semantic_support(
    relevance: float | None,
) -> None:
    tenant_id = uuid4()

    item = replace(
        _evidence(tenant_id),
        relevance=relevance,
    )

    result = EvidenceEngine().assess(
        tenant_id=tenant_id,
        evidence=[item],
    )

    assert result.ready_for_verification is True
    assert result.trust_state is None


@pytest.mark.parametrize(
    "strategy",
    [
        RetrievalStrategy.GRAPH,
        RetrievalStrategy.SQL,
    ],
)
def test_engine_supports_future_evidence_contracts(
    strategy: RetrievalStrategy,
) -> None:
    tenant_id = uuid4()

    is_graph = strategy is RetrievalStrategy.GRAPH

    item = Evidence(
        evidence_id=str(uuid4()),
        tenant_id=tenant_id,
        excerpt="Authorized structured evidence.",
        retrieval_method=strategy,
        document_id=uuid4() if is_graph else None,
        version_id=uuid4() if is_graph else None,
        chunk_id=uuid4() if is_graph else None,
        authorization_verified=True,
    )

    result = EvidenceEngine().assess(
        tenant_id=tenant_id,
        evidence=[item],
    )

    assert result.ready_for_verification is True
    assert result.document_count == (1 if is_graph else 0)
    assert result.trust_state is None
