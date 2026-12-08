from collections.abc import Sequence
from math import isfinite
from uuid import UUID

from sentineliq.contracts.evidence import Evidence
from sentineliq.contracts.query import RetrievalStrategy
from sentineliq.retrieval.access import RetrievalAccessScope
from sentineliq.retrieval.models import RetrievalResult


class EvidenceAuthorizationError(PermissionError):
    pass


class EvidenceAdapter:
    def build(
        self,
        *,
        results: Sequence[RetrievalResult],
        tenant_id: UUID,
        access_scope: RetrievalAccessScope,
    ) -> tuple[Evidence, ...]:
        self._validate_scope(
            tenant_id=tenant_id,
            access_scope=access_scope,
        )

        evidence: list[Evidence] = []

        seen: set[tuple[UUID, UUID, UUID]] = set()

        for result in results:
            self._validate_document(
                result=result,
                access_scope=access_scope,
            )

            if not result.content.strip():
                continue

            key = (
                result.document_id,
                result.document_version_id,
                result.chunk_id,
            )

            if key in seen:
                continue

            seen.add(key)

            evidence.append(
                self._convert(
                    result=result,
                    tenant_id=tenant_id,
                )
            )

        return tuple(evidence)

    @staticmethod
    def _validate_scope(
        *,
        tenant_id: UUID,
        access_scope: RetrievalAccessScope,
    ) -> None:
        if access_scope.tenant_id != tenant_id:
            raise EvidenceAuthorizationError("Evidence access scope tenant mismatch")

        if not access_scope.policies_resolved:
            raise EvidenceAuthorizationError("Evidence requires resolved access policies")

        if access_scope.allowed_document_ids is None:
            raise EvidenceAuthorizationError("Evidence requires an explicit document allowlist")

    @staticmethod
    def _validate_document(
        *,
        result: RetrievalResult,
        access_scope: RetrievalAccessScope,
    ) -> None:
        allowed = access_scope.allowed_document_ids

        if allowed is None or result.document_id not in allowed:
            raise EvidenceAuthorizationError("Retrieved document is outside the authorized scope")

    @staticmethod
    def _strategy(
        retrieval_method: str,
    ) -> RetrievalStrategy:
        method = retrieval_method.casefold()

        if method == "sql":
            return RetrievalStrategy.SQL

        if method == "graph":
            return RetrievalStrategy.GRAPH

        if "temporal" in method:
            return RetrievalStrategy.TEMPORAL

        if "hybrid" in method:
            return RetrievalStrategy.HYBRID

        has_dense = "dense" in method

        has_sparse = "bm25" in method or "sparse" in method

        if has_dense and has_sparse:
            return RetrievalStrategy.HYBRID

        if has_dense:
            return RetrievalStrategy.DENSE

        if has_sparse:
            return RetrievalStrategy.SPARSE

        if "rrf" in method:
            return RetrievalStrategy.HYBRID

        raise ValueError(f"Unsupported evidence retrieval method: {retrieval_method}")

    @staticmethod
    def _valid_score(
        score: float | None,
    ) -> float | None:
        if score is None:
            return None

        if isinstance(score, bool):
            return None

        if not isfinite(score):
            return None

        if not 0.0 <= score <= 1.0:
            return None

        return score

    def _convert(
        self,
        *,
        result: RetrievalResult,
        tenant_id: UUID,
    ) -> Evidence:
        expanded = result.child_chunk_id is not None

        chunk_id = result.child_chunk_id if expanded else result.chunk_id

        parent_id = result.chunk_id if expanded else None

        rerank_score = self._valid_score(result.rerank_score)

        relevance = None if expanded else rerank_score

        evidence_id = (
            f"{tenant_id}:{result.document_id}:{result.document_version_id}:{result.chunk_id}"
        )

        source_location = f"page:{result.page_number}" if result.page_number is not None else None

        return Evidence(
            evidence_id=evidence_id,
            tenant_id=tenant_id,
            excerpt=result.content,
            retrieval_method=self._strategy(result.retrieval_method),
            document_id=result.document_id,
            version_id=result.document_version_id,
            parent_id=parent_id,
            chunk_id=chunk_id,
            page_number=result.page_number,
            source_location=source_location,
            relevance=relevance,
            authorization_verified=True,
            provenance={
                "document_title": result.document_title,
                "version_number": result.version_number,
                "retrieval_method": result.retrieval_method,
                "effective_from": (
                    result.effective_from.isoformat() if result.effective_from is not None else None
                ),
                "effective_until": (
                    result.effective_until.isoformat()
                    if result.effective_until is not None
                    else None
                ),
                "version_status": result.version_status,
                "temporal_targets": result.temporal_targets,
                "similarity": result.similarity,
                "dense_score": result.dense_score,
                "sparse_score": result.sparse_score,
                "fusion_score": result.fusion_score,
                "rerank_score": rerank_score,
                "rerank_score_scope": ("child_chunk" if expanded else "retrieved_chunk"),
                "dense_rank": result.dense_rank,
                "sparse_rank": result.sparse_rank,
                "parent_expanded": expanded,
            },
        )
