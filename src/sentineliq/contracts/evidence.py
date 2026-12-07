from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from uuid import UUID

from sentineliq.contracts.query import RetrievalStrategy


class TrustState(str, Enum):
    SUPPORTED = "supported"
    PARTIALLY_SUPPORTED = "partially_supported"
    CONFLICTING = "conflicting"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    NO_EVIDENCE = "no_evidence"
    UNAUTHORIZED = "unauthorized"


@dataclass(frozen=True, slots=True)
class Evidence:
    evidence_id: str
    tenant_id: UUID

    excerpt: str
    retrieval_method: RetrievalStrategy

    source_id: UUID | None = None
    document_id: UUID | None = None
    version_id: UUID | None = None
    section_id: UUID | None = None
    parent_id: UUID | None = None
    chunk_id: UUID | None = None

    page_number: int | None = None
    source_location: str | None = None

    relevance: float | None = None
    authority: float | None = None
    freshness: float | None = None
    applicability: float | None = None

    authorization_verified: bool = False

    supporting_claims: tuple[str, ...] = ()

    provenance: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        scores = (
            self.relevance,
            self.authority,
            self.freshness,
            self.applicability,
        )

        for score in scores:
            if score is not None and not 0 <= score <= 1:
                raise ValueError("evidence scores must be between 0 and 1")


@dataclass(frozen=True, slots=True)
class Claim:
    claim_id: int

    text: str

    citation_numbers: tuple[int, ...]

    def __post_init__(self) -> None:
        if self.claim_id < 1:
            raise ValueError("claim_id must be positive")

        if not self.text.strip():
            raise ValueError("Claim text cannot be empty")

        if any(number < 1 for number in self.citation_numbers):
            raise ValueError("Citation numbers must be positive")

        if len(set(self.citation_numbers)) != len(self.citation_numbers):
            raise ValueError("Claim citations must be unique")


@dataclass(frozen=True, slots=True)
class ClaimVerification:
    claim: Claim

    evidence_ids: tuple[str, ...]

    trust_state: TrustState

    reason: str

    semantic_checked: bool = False

    confidence: float | None = None

    api_calls: int = 0

    latency_ms: float = 0.0


@dataclass(frozen=True, slots=True)
class ClaimAudit:
    claims: tuple[ClaimVerification, ...]

    extraction_complete: bool

    budget_exhausted: bool

    api_calls: int

    latency_ms: float

    @property
    def total_claims(self) -> int:
        return len(self.claims)

    @property
    def supported_claims(self) -> int:
        return sum(
            item.trust_state is TrustState.SUPPORTED and item.semantic_checked
            for item in self.claims
        )

    @property
    def all_extracted_claims_supported(self) -> bool:
        return (
            bool(self.claims)
            and not self.budget_exhausted
            and self.supported_claims == self.total_claims
        )
