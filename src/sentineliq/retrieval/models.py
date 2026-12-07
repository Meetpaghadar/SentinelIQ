from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    chunk_id: UUID
    document_id: UUID
    document_title: str
    document_version_id: UUID
    version_number: int
    page_number: int | None
    content: str
    similarity: float

    dense_score: float | None = None
    sparse_score: float | None = None
    fusion_score: float | None = None

    dense_rank: int | None = None
    sparse_rank: int | None = None

    retrieval_method: str = "unknown"
    child_chunk_id: UUID | None = None

    rerank_score: float | None = None

    effective_from: datetime | None = None
    effective_until: datetime | None = None

    version_status: str | None = None

    temporal_targets: tuple[str, ...] = ()

    def with_updates(
        self,
        **changes: object,
    ) -> "RetrievalResult":
        return replace(
            self,
            **changes,
        )
