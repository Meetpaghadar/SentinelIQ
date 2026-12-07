from datetime import datetime, timezone
from uuid import uuid4

from sentineliq.contracts.query import RetrievalStrategy
from sentineliq.evidence.adapter import EvidenceAdapter
from sentineliq.retrieval.access import RetrievalAccessScope
from sentineliq.retrieval.fusion import reciprocal_rank_fusion
from sentineliq.retrieval.models import RetrievalResult

TENANT_ID = uuid4()

DOCUMENT_ID = uuid4()

VERSION_ID = uuid4()

CHUNK_ID = uuid4()

START = datetime(2024, 1, 1, tzinfo=timezone.utc)

END = datetime(2025, 1, 1, tzinfo=timezone.utc)


def make_result() -> RetrievalResult:
    return RetrievalResult(
        chunk_id=CHUNK_ID,
        document_id=DOCUMENT_ID,
        document_title=("Payment Gateway Access Control Policy"),
        document_version_id=VERSION_ID,
        version_number=1,
        page_number=1,
        content="MFA is required for administrators.",
        similarity=0.9,
        retrieval_method="temporal+hybrid",
        effective_from=START,
        effective_until=END,
        version_status="superseded",
        temporal_targets=("2024",),
    )


def make_scope() -> RetrievalAccessScope:
    return RetrievalAccessScope(
        tenant_id=TENANT_ID,
        allowed_document_ids=frozenset({DOCUMENT_ID}),
        policies_resolved=True,
    )


def make_evidence(
    result: RetrievalResult,
):
    return EvidenceAdapter().build(
        results=[result],
        tenant_id=TENANT_ID,
        access_scope=make_scope(),
    )[0]


def test_retrieval_result_preserves_temporal_fields():
    result = make_result()

    assert result.effective_from == START

    assert result.effective_until == END

    assert result.version_status == "superseded"

    assert result.temporal_targets == ("2024",)


def test_with_updates_preserves_temporal_fields():
    result = make_result()

    updated = result.with_updates(
        rerank_score=0.95,
    )

    assert updated.rerank_score == 0.95

    assert updated.effective_from == START

    assert updated.effective_until == END

    assert updated.version_status == "superseded"

    assert updated.temporal_targets == ("2024",)


def test_rrf_preserves_version_metadata():
    dense = make_result().with_updates(
        retrieval_method="dense",
        dense_score=0.9,
    )

    sparse = make_result().with_updates(
        retrieval_method="bm25",
        sparse_score=2.1,
    )

    results = reciprocal_rank_fusion(
        dense_results=[dense],
        sparse_results=[sparse],
        limit=5,
    )

    assert len(results) == 1

    result = results[0]

    assert result.effective_from == START

    assert result.effective_until == END

    assert result.version_status == "superseded"

    assert result.temporal_targets == ("2024",)


def test_temporal_strategy_recognized():
    evidence = make_evidence(make_result())

    assert evidence.retrieval_method is RetrievalStrategy.TEMPORAL


def test_temporal_provenance_timestamps_serializable():
    evidence = make_evidence(make_result())

    assert evidence.provenance["effective_from"] == START.isoformat()

    assert evidence.provenance["effective_until"] == END.isoformat()


def test_version_status_in_canonical_provenance():
    evidence = make_evidence(make_result())

    assert evidence.provenance["version_status"] == "superseded"


def test_temporal_targets_in_canonical_provenance():
    evidence = make_evidence(
        make_result().with_updates(
            temporal_targets=(
                "2024",
                "2025",
            )
        )
    )

    assert evidence.provenance["temporal_targets"] == (
        "2024",
        "2025",
    )


def test_undated_document_remains_compatible():
    result = make_result().with_updates(
        retrieval_method="hybrid",
        effective_from=None,
        effective_until=None,
        version_status=None,
        temporal_targets=(),
    )

    evidence = make_evidence(result)

    assert evidence.retrieval_method is RetrievalStrategy.HYBRID

    assert evidence.provenance["effective_from"] is None

    assert evidence.provenance["effective_until"] is None

    assert evidence.provenance["temporal_targets"] == ()


def test_temporal_parent_evidence_preserves_provenance():
    child_id = uuid4()

    result = make_result().with_updates(
        child_chunk_id=child_id,
        retrieval_method="temporal+hybrid+parent",
        rerank_score=0.95,
    )

    evidence = make_evidence(result)

    assert evidence.parent_id == CHUNK_ID

    assert evidence.chunk_id == child_id

    assert evidence.version_id == VERSION_ID

    assert evidence.relevance is None

    assert evidence.provenance["parent_expanded"] is True

    assert evidence.provenance["version_status"] == "superseded"
