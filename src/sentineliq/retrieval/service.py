import logging
from dataclasses import dataclass
from time import perf_counter
from uuid import UUID

from sqlalchemy.orm import Session

from sentineliq.embeddings.service import (
    EmbeddingService,
)
from sentineliq.retrieval.access import (
    RetrievalAccessScope,
)
from sentineliq.retrieval.dense import (
    DenseRetriever,
)
from sentineliq.retrieval.fusion import (
    reciprocal_rank_fuse_lists,
    reciprocal_rank_fusion,
    unique_merge,
)
from sentineliq.retrieval.models import (
    RetrievalResult,
)
from sentineliq.retrieval.parent_expansion import (
    ParentExpander,
)
from sentineliq.retrieval.reranker import (
    LLMReranker,
)
from sentineliq.retrieval.sparse import (
    BM25Retriever,
)

DEFAULT_CANDIDATE_K = 40
DEFAULT_FUSION_K = 20

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RetrievalMetrics:
    dense_latency_ms: float = 0.0
    dense_candidate_count: int = 0

    sparse_latency_ms: float = 0.0
    sparse_candidate_count: int = 0

    fusion_latency_ms: float = 0.0
    fused_candidate_count: int = 0

    rerank_latency_ms: float = 0.0
    rerank_candidate_count: int = 0
    rerank_fallback_used: bool = False

    parent_expansion_latency_ms: float = 0.0
    final_result_count: int = 0


class RetrievalService:
    def __init__(
        self,
        embedding_service: EmbeddingService,
    ) -> None:
        self._dense_retriever = DenseRetriever(embedding_service)
        self._sparse_retriever = BM25Retriever()
        self._reranker = LLMReranker()
        self._parent_expander = ParentExpander()

        self._last_metrics = RetrievalMetrics()

    def metrics(self) -> RetrievalMetrics:
        return self._last_metrics

    def search_dense(
        self,
        session: Session,
        tenant_id: UUID,
        query: str,
        access_scope: RetrievalAccessScope,
        limit: int = 5,
    ) -> list[RetrievalResult]:
        if limit <= 0:
            raise ValueError("limit must be greater than zero")

        candidate_k = max(
            DEFAULT_CANDIDATE_K,
            limit,
        )

        started = perf_counter()

        results = self._dense_retriever.search(
            session,
            tenant_id=tenant_id,
            query=query,
            candidate_k=candidate_k,
            access_scope=access_scope,
        )

        dense_latency_ms = (perf_counter() - started) * 1000.0

        selected = results[:limit]

        self._last_metrics = RetrievalMetrics(
            dense_latency_ms=dense_latency_ms,
            dense_candidate_count=len(results),
            final_result_count=len(selected),
        )

        return selected

    def search_sparse(
        self,
        session: Session,
        tenant_id: UUID,
        query: str,
        access_scope: RetrievalAccessScope,
        limit: int = 5,
    ) -> list[RetrievalResult]:
        if limit <= 0:
            raise ValueError("limit must be greater than zero")

        candidate_k = max(
            DEFAULT_CANDIDATE_K,
            limit,
        )

        started = perf_counter()

        results = self._sparse_retriever.search(
            session,
            tenant_id=tenant_id,
            query=query,
            candidate_k=candidate_k,
            access_scope=access_scope,
        )

        sparse_latency_ms = (perf_counter() - started) * 1000.0

        selected = results[:limit]

        self._last_metrics = RetrievalMetrics(
            sparse_latency_ms=sparse_latency_ms,
            sparse_candidate_count=len(results),
            final_result_count=len(selected),
        )

        return selected

    def search_hybrid(
        self,
        session: Session,
        tenant_id: UUID,
        query: str,
        access_scope: RetrievalAccessScope,
        limit: int = 20,
        candidate_k: int | None = None,
    ) -> list[RetrievalResult]:
        if limit <= 0:
            raise ValueError("limit must be greater than zero")

        resolved_candidate_k = max(
            candidate_k or DEFAULT_CANDIDATE_K,
            limit * 2,
        )

        dense_started = perf_counter()

        dense_results = self._dense_retriever.search(
            session,
            tenant_id=tenant_id,
            query=query,
            candidate_k=resolved_candidate_k,
            access_scope=access_scope,
        )

        dense_latency_ms = (perf_counter() - dense_started) * 1000.0

        sparse_started = perf_counter()

        sparse_results = self._sparse_retriever.search(
            session,
            tenant_id=tenant_id,
            query=query,
            candidate_k=resolved_candidate_k,
            access_scope=access_scope,
        )

        sparse_latency_ms = (perf_counter() - sparse_started) * 1000.0

        fusion_started = perf_counter()

        fused = reciprocal_rank_fusion(
            dense_results=dense_results,
            sparse_results=sparse_results,
            limit=limit,
        )

        fusion_latency_ms = (perf_counter() - fusion_started) * 1000.0

        self._last_metrics = RetrievalMetrics(
            dense_latency_ms=dense_latency_ms,
            dense_candidate_count=len(dense_results),
            sparse_latency_ms=sparse_latency_ms,
            sparse_candidate_count=len(sparse_results),
            fusion_latency_ms=fusion_latency_ms,
            fused_candidate_count=len(fused),
            final_result_count=len(fused),
        )

        return fused

    def search(
        self,
        session: Session,
        tenant_id: UUID,
        query: str,
        access_scope: RetrievalAccessScope,
        limit: int = 5,
        candidate_k: int | None = None,
        rerank: bool = True,
        parent_expansion: bool = True,
    ) -> list[RetrievalResult]:
        if limit <= 0:
            raise ValueError("limit must be greater than zero")

        fused_limit = max(DEFAULT_FUSION_K, limit) if rerank else limit

        fused = self.search_hybrid(
            session=session,
            tenant_id=tenant_id,
            query=query,
            limit=fused_limit,
            access_scope=access_scope,
            candidate_k=candidate_k,
        )

        hybrid_metrics = getattr(self, "_last_metrics", RetrievalMetrics())

        children = fused[:limit]

        rerank_latency_ms = 0.0
        rerank_candidate_count = 0
        rerank_fallback_used = False

        if rerank:
            rerank_candidate_count = len(fused)

            started = perf_counter()

            try:
                children = self._reranker.rerank(
                    query=query,
                    candidates=fused,
                    limit=limit,
                )
            except (RuntimeError, ValueError, TypeError):
                logger.exception(
                    "reranker_failed_using_hybrid_order",
                    extra={
                        "candidate_count": len(fused),
                        "limit": limit,
                    },
                )

                rerank_fallback_used = True
                children = fused[:limit]

            rerank_latency_ms = (perf_counter() - started) * 1000.0

        parent_expansion_latency_ms = 0.0

        if not parent_expansion:
            final_results = children[:limit]

            self._last_metrics = RetrievalMetrics(
                dense_latency_ms=hybrid_metrics.dense_latency_ms,
                dense_candidate_count=hybrid_metrics.dense_candidate_count,
                sparse_latency_ms=hybrid_metrics.sparse_latency_ms,
                sparse_candidate_count=hybrid_metrics.sparse_candidate_count,
                fusion_latency_ms=hybrid_metrics.fusion_latency_ms,
                fused_candidate_count=hybrid_metrics.fused_candidate_count,
                rerank_latency_ms=rerank_latency_ms,
                rerank_candidate_count=rerank_candidate_count,
                rerank_fallback_used=rerank_fallback_used,
                final_result_count=len(final_results),
            )

            return final_results

        started = perf_counter()

        expanded = self._parent_expander.expand(
            session,
            children=children,
            access_scope=access_scope,
        )

        parent_expansion_latency_ms = (perf_counter() - started) * 1000.0

        final_results = expanded[:limit]

        self._last_metrics = RetrievalMetrics(
            dense_latency_ms=hybrid_metrics.dense_latency_ms,
            dense_candidate_count=hybrid_metrics.dense_candidate_count,
            sparse_latency_ms=hybrid_metrics.sparse_latency_ms,
            sparse_candidate_count=hybrid_metrics.sparse_candidate_count,
            fusion_latency_ms=hybrid_metrics.fusion_latency_ms,
            fused_candidate_count=hybrid_metrics.fused_candidate_count,
            rerank_latency_ms=rerank_latency_ms,
            rerank_candidate_count=rerank_candidate_count,
            rerank_fallback_used=rerank_fallback_used,
            parent_expansion_latency_ms=parent_expansion_latency_ms,
            final_result_count=len(final_results),
        )

        return final_results

    def search_multi(
        self,
        session: Session,
        tenant_id: UUID,
        queries: list[str],
        *,
        original_query: str,
        access_scope: RetrievalAccessScope,
        limit: int = 5,
        candidate_k: int | None = None,
        fusion: str = "rrf",
        rerank: bool = True,
        parent_expansion: bool = True,
    ) -> list[RetrievalResult]:
        if limit <= 0:
            raise ValueError("limit must be greater than zero")

        if not queries:
            raise ValueError("at least one query is required")

        fused_limit = max(DEFAULT_FUSION_K, limit) if rerank else limit

        ranked_lists: list[list[RetrievalResult]] = []

        dense_latency_ms = 0.0
        sparse_latency_ms = 0.0
        fusion_latency_ms = 0.0

        dense_candidate_count = 0
        sparse_candidate_count = 0

        for query in queries:
            results = self.search_hybrid(
                session=session,
                tenant_id=tenant_id,
                query=query,
                limit=fused_limit,
                access_scope=access_scope,
                candidate_k=candidate_k,
            )

            metrics = self._last_metrics

            dense_latency_ms += metrics.dense_latency_ms
            sparse_latency_ms += metrics.sparse_latency_ms
            fusion_latency_ms += metrics.fusion_latency_ms

            dense_candidate_count += metrics.dense_candidate_count
            sparse_candidate_count += metrics.sparse_candidate_count

            ranked_lists.append(results)

        fusion_started = perf_counter()

        if fusion == "rrf":
            fused = reciprocal_rank_fuse_lists(
                ranked_lists,
                limit=fused_limit,
            )
        else:
            fused = unique_merge(
                ranked_lists,
                limit=fused_limit,
            )

        fusion_latency_ms += (perf_counter() - fusion_started) * 1000.0

        children = fused[:limit]

        rerank_latency_ms = 0.0
        rerank_candidate_count = 0
        rerank_fallback_used = False

        if rerank:
            rerank_candidate_count = len(fused)

            started = perf_counter()

            try:
                children = self._reranker.rerank(
                    query=original_query,
                    candidates=fused,
                    limit=limit,
                )
            except (RuntimeError, ValueError, TypeError):
                logger.exception(
                    "reranker_failed_using_hybrid_order",
                    extra={
                        "candidate_count": len(fused),
                        "limit": limit,
                    },
                )

                rerank_fallback_used = True
                children = fused[:limit]

            rerank_latency_ms = (perf_counter() - started) * 1000.0

        parent_expansion_latency_ms = 0.0

        if not parent_expansion:
            final_results = children[:limit]

            self._last_metrics = RetrievalMetrics(
                dense_latency_ms=dense_latency_ms,
                dense_candidate_count=dense_candidate_count,
                sparse_latency_ms=sparse_latency_ms,
                sparse_candidate_count=sparse_candidate_count,
                fusion_latency_ms=fusion_latency_ms,
                fused_candidate_count=len(fused),
                rerank_latency_ms=rerank_latency_ms,
                rerank_candidate_count=rerank_candidate_count,
                rerank_fallback_used=rerank_fallback_used,
                final_result_count=len(final_results),
            )

            return final_results

        started = perf_counter()

        expanded = self._parent_expander.expand(
            session,
            children=children,
            access_scope=access_scope,
        )

        parent_expansion_latency_ms = (perf_counter() - started) * 1000.0

        final_results = expanded[:limit]

        self._last_metrics = RetrievalMetrics(
            dense_latency_ms=dense_latency_ms,
            dense_candidate_count=dense_candidate_count,
            sparse_latency_ms=sparse_latency_ms,
            sparse_candidate_count=sparse_candidate_count,
            fusion_latency_ms=fusion_latency_ms,
            fused_candidate_count=len(fused),
            rerank_latency_ms=rerank_latency_ms,
            rerank_candidate_count=rerank_candidate_count,
            rerank_fallback_used=rerank_fallback_used,
            parent_expansion_latency_ms=parent_expansion_latency_ms,
            final_result_count=len(final_results),
        )

        return final_results
