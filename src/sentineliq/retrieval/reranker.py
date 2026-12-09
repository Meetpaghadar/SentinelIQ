import logging
from dataclasses import dataclass

from sentineliq.contracts import RerankerProvider
from sentineliq.providers.openai_reranker import (
    OpenAIRerankerProvider,
)
from sentineliq.querying.security import SecurityGuard
from sentineliq.retrieval.models import RetrievalResult

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RerankedResult:
    result: RetrievalResult
    score: float


class LLMReranker:
    def __init__(
        self,
        provider: RerankerProvider | None = None,
    ) -> None:
        self._provider = provider or OpenAIRerankerProvider()

    def rerank(
        self,
        *,
        query: str,
        candidates: list[RetrievalResult],
        limit: int,
    ) -> list[RetrievalResult]:
        if limit <= 0:
            raise ValueError("limit must be greater than zero")

        if not candidates:
            return []

        if SecurityGuard.inspect_text(query).blocked or any(
            SecurityGuard.inspect_text(candidate.content).blocked
            or SecurityGuard.inspect_text(candidate.document_title).blocked
            for candidate in candidates
        ):
            logger.warning(
                "reranking_security_blocked",
                extra={"candidate_count": len(candidates)},
            )
            # Never send suspicious candidates to the provider.
            return candidates[:limit]

        documents = [
            "\n".join(
                [
                    f"Document: {candidate.document_title}",
                    f"Page: {candidate.page_number}",
                    "Content:",
                    candidate.content[:1600],
                ]
            )
            for candidate in candidates
        ]

        scores = self._provider.rerank(
            query=query,
            documents=documents,
        )

        if len(scores) != len(candidates):
            raise ValueError("Reranker provider returned incorrect number of scores")

        ranked = [
            RerankedResult(
                result=candidate,
                score=score,
            )
            for candidate, score in zip(
                candidates,
                scores,
                strict=True,
            )
        ]

        ranked.sort(
            key=lambda item: (
                item.score,
                item.result.fusion_score or 0.0,
            ),
            reverse=True,
        )

        return [
            item.result.with_updates(
                rerank_score=item.score,
            )
            for item in ranked[:limit]
        ]
