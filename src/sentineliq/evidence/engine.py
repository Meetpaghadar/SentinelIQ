from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sentineliq.contracts.evidence import (
    Evidence,
    TrustState,
)
from sentineliq.contracts.query import RetrievalStrategy
from sentineliq.evidence.adapter import (
    EvidenceAuthorizationError,
)


@dataclass(frozen=True, slots=True)
class EvidenceAssessment:
    evidence: tuple[Evidence, ...]

    received_count: int
    eligible_count: int
    duplicate_count: int
    empty_count: int

    document_count: int

    ready_for_verification: bool

    trust_state: TrustState | None = None
    reason: str | None = None


class EvidenceEngine:
    def assess(
        self,
        *,
        tenant_id: UUID,
        evidence: Sequence[Evidence],
    ) -> EvidenceAssessment:
        eligible: list[Evidence] = []
        seen: dict[str, Evidence] = {}

        duplicate_count = 0
        empty_count = 0

        for item in evidence:
            self._validate_authorization(
                tenant_id=tenant_id,
                evidence=item,
            )

            self._validate_identity(item)

            previous = seen.get(item.evidence_id)

            if previous is not None:
                if previous != item:
                    raise ValueError("Conflicting evidence identity")

                duplicate_count += 1
                continue

            seen[item.evidence_id] = item

            if not item.excerpt.strip():
                empty_count += 1
                continue

            eligible.append(item)

        document_ids = {item.document_id for item in eligible if item.document_id is not None}

        trust_state = None
        reason = None

        if not evidence:
            trust_state = TrustState.NO_EVIDENCE
            reason = "no_evidence_retrieved"

        elif not eligible:
            trust_state = TrustState.INSUFFICIENT_EVIDENCE
            reason = "no_usable_evidence"

        return EvidenceAssessment(
            evidence=tuple(eligible),
            received_count=len(evidence),
            eligible_count=len(eligible),
            duplicate_count=duplicate_count,
            empty_count=empty_count,
            document_count=len(document_ids),
            ready_for_verification=bool(eligible),
            trust_state=trust_state,
            reason=reason,
        )

    @staticmethod
    def _validate_authorization(
        *,
        tenant_id: UUID,
        evidence: Evidence,
    ) -> None:
        if evidence.tenant_id != tenant_id:
            raise EvidenceAuthorizationError("Evidence tenant mismatch")

        if evidence.authorization_verified is not True:
            raise EvidenceAuthorizationError("Evidence authorization is not verified")

    @staticmethod
    def _validate_identity(
        evidence: Evidence,
    ) -> None:
        if not evidence.evidence_id.strip():
            raise ValueError("Evidence identity cannot be empty")

        document_strategies = {
            RetrievalStrategy.DENSE,
            RetrievalStrategy.SPARSE,
            RetrievalStrategy.HYBRID,
            RetrievalStrategy.TEMPORAL,
            RetrievalStrategy.GRAPH,
            RetrievalStrategy.SQL,
        }

        if evidence.retrieval_method in document_strategies:
            if (
                evidence.document_id is None
                or evidence.version_id is None
                or evidence.chunk_id is None
            ):
                raise ValueError(
                    "Document evidence requires document, version and chunk provenance"
                )
