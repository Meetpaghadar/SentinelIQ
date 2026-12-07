from collections.abc import Sequence
from datetime import datetime, timezone
from typing import cast
from unittest.mock import MagicMock
from uuid import uuid4

from sqlalchemy.orm import Session

from sentineliq.retrieval.access import RetrievalAccessScope
from sentineliq.retrieval.models import RetrievalResult
from sentineliq.retrieval.parent_expansion import ParentExpander
from sentineliq.retrieval.reranker import LLMReranker


class FixedRerankerProvider:
    def __init__(
        self,
        scores: list[float],
    ) -> None:
        self.scores = scores
        self.calls = 0

    def rerank(
        self,
        *,
        query: str,
        documents: Sequence[str],
    ) -> list[float]:
        del query, documents

        self.calls += 1

        return self.scores


def _result(
    content: str = "Employees must use MFA.",
) -> RetrievalResult:
    return RetrievalResult(
        chunk_id=uuid4(),
        document_id=uuid4(),
        document_title="Security Policy",
        document_version_id=uuid4(),
        version_number=1,
        page_number=1,
        content=content,
        similarity=0.8,
        dense_score=0.8,
        sparse_score=4.2,
        fusion_score=0.03,
        retrieval_method="dense+bm25",
    )


def test_rerank_score_defaults_to_none() -> None:
    result = _result()

    assert result.rerank_score is None


def test_reranker_preserves_scores() -> None:
    provider = FixedRerankerProvider(
        scores=[0.3, 0.95, 0.7],
    )

    reranker = LLMReranker(provider=provider)

    first = _result("First candidate.")
    second = _result("Second candidate.")
    third = _result("Third candidate.")

    results = reranker.rerank(
        query="What is the MFA policy?",
        candidates=[first, second, third],
        limit=3,
    )

    assert provider.calls == 1

    assert [result.chunk_id for result in results] == [
        second.chunk_id,
        third.chunk_id,
        first.chunk_id,
    ]

    assert [result.rerank_score for result in results] == [
        0.95,
        0.7,
        0.3,
    ]


def test_reranker_preserves_original_metadata() -> None:
    provider = FixedRerankerProvider(
        scores=[0.91],
    )

    reranker = LLMReranker(provider=provider)

    original = _result()

    results = reranker.rerank(
        query="What is MFA?",
        candidates=[original],
        limit=1,
    )

    result = results[0]

    assert result.rerank_score == 0.91
    assert result.chunk_id == original.chunk_id
    assert result.document_id == original.document_id
    assert result.document_version_id == original.document_version_id
    assert result.content == original.content
    assert result.similarity == original.similarity
    assert result.dense_score == original.dense_score
    assert result.sparse_score == original.sparse_score
    assert result.fusion_score == original.fusion_score

    # Original immutable result remains unchanged.
    assert original.rerank_score is None


def test_reranking_retains_top_k_behavior() -> None:
    provider = FixedRerankerProvider(
        scores=[0.1, 0.9, 0.6],
    )

    reranker = LLMReranker(provider=provider)

    results = reranker.rerank(
        query="What is MFA?",
        candidates=[
            _result("First"),
            _result("Second"),
            _result("Third"),
        ],
        limit=2,
    )

    assert len(results) == 2

    assert [result.rerank_score for result in results] == [
        0.9,
        0.6,
    ]


def test_empty_candidates_do_not_call_provider() -> None:
    provider = FixedRerankerProvider(
        scores=[],
    )

    reranker = LLMReranker(provider=provider)

    results = reranker.rerank(
        query="What is MFA?",
        candidates=[],
        limit=5,
    )

    assert results == []
    assert provider.calls == 0


def test_parent_expansion_preserves_rerank_score() -> None:
    tenant_id = uuid4()
    parent_id = uuid4()

    effective_from = datetime(
        2024,
        1,
        1,
        tzinfo=timezone.utc,
    )

    effective_until = datetime(
        2025,
        1,
        1,
        tzinfo=timezone.utc,
    )

    child = _result().with_updates(
        rerank_score=0.92,
        effective_from=effective_from,
        effective_until=effective_until,
        version_status="superseded",
        temporal_targets=("2024",),
    )

    mock_session = MagicMock()

    mock_session.execute.return_value.mappings.return_value.all.return_value = [
        {
            "chunk_id": child.chunk_id,
            "parent_id": parent_id,
            "parent_content": ("All employees must use MFA when accessing enterprise systems."),
            "parent_page_number": 2,
            "document_id": child.document_id,
            "document_title": child.document_title,
            "document_version_id": child.document_version_id,
            "version_number": child.version_number,
            # Temporal version metadata.
            "effective_from": effective_from,
            "effective_until": effective_until,
            "version_status": "superseded",
        }
    ]

    expander = ParentExpander()

    from sentineliq.retrieval.access import historical_snapshot

    results = expander.expand(
        session=cast(Session, mock_session),
        children=[child],
        access_scope=RetrievalAccessScope(
            tenant_id=tenant_id,
            snapshot=historical_snapshot(
                datetime(
                    2024,
                    6,
                    1,
                    tzinfo=timezone.utc,
                )
            ),
        ),
    )

    assert len(results) == 1

    parent = results[0]

    # Original retrieval metadata.
    assert parent.chunk_id == parent_id
    assert parent.child_chunk_id == child.chunk_id
    assert parent.rerank_score == 0.92
    assert parent.dense_score == child.dense_score
    assert parent.sparse_score == child.sparse_score
    assert parent.fusion_score == child.fusion_score
    assert parent.document_version_id == child.document_version_id
    assert parent.retrieval_method.endswith("+parent")

    # Temporal metadata must survive parent expansion.
    assert parent.effective_from == effective_from
    assert parent.effective_until == effective_until
    assert parent.version_status == "superseded"
    assert parent.temporal_targets == ("2024",)
