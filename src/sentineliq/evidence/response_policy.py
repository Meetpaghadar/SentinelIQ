from dataclasses import dataclass

from sentineliq.contracts.evidence import TrustState
from sentineliq.evidence.citations import ABSTENTION_ANSWER
from sentineliq.evidence.verifier import VerificationResult


CONFLICT_ANSWER = (
    "The available sources contain conflicting information. "
    "A reliable conclusion cannot be provided until "
    "the conflicting evidence is resolved."
)

PARTIAL_ANSWER = (
    "The available sources support only part of the "
    "requested information. A complete answer cannot "
    "be reliably verified."
)

UNAUTHORIZED_ANSWER = ABSTENTION_ANSWER

VERIFICATION_UNAVAILABLE_ANSWER = (
    "The answer could not be reliably verified. Please try again later."
)


@dataclass(frozen=True, slots=True)
class TrustResponse:
    answer: str
    trust_state: TrustState
    release_candidate: bool
    requires_review: bool
    reason: str


class TrustResponsePolicy:
    def resolve(
        self,
        *,
        candidate_answer: str,
        verification: VerificationResult,
    ) -> TrustResponse:
        trust_state = verification.trust_state

        if trust_state is TrustState.UNAUTHORIZED:
            return TrustResponse(
                answer=UNAUTHORIZED_ANSWER,
                trust_state=trust_state,
                release_candidate=False,
                requires_review=False,
                reason="unauthorized_evidence",
            )

        if trust_state is TrustState.CONFLICTING:
            return TrustResponse(
                answer=CONFLICT_ANSWER,
                trust_state=trust_state,
                release_candidate=False,
                requires_review=True,
                reason="unresolved_evidence_conflict",
            )

        if verification.reason in {
            "verification_provider_error",
            "invalid_verification_choice",
            "invalid_verification_confidence",
        }:
            return TrustResponse(
                answer=VERIFICATION_UNAVAILABLE_ANSWER,
                trust_state=TrustState.INSUFFICIENT_EVIDENCE,
                release_candidate=False,
                requires_review=False,
                reason="verification_unavailable",
            )

        if (
            trust_state is TrustState.SUPPORTED
            and verification.release_original
            and verification.citations.passed
            and verification.semantic_checked
            and candidate_answer.strip()
        ):
            return TrustResponse(
                answer=candidate_answer,
                trust_state=trust_state,
                release_candidate=True,
                requires_review=False,
                reason="verified_answer",
            )

        if trust_state is TrustState.PARTIALLY_SUPPORTED:
            return TrustResponse(
                answer=PARTIAL_ANSWER,
                trust_state=trust_state,
                release_candidate=False,
                requires_review=True,
                reason="partial_claim_support",
            )

        return TrustResponse(
            answer=ABSTENTION_ANSWER,
            trust_state=(
                TrustState.INSUFFICIENT_EVIDENCE
                if trust_state is TrustState.SUPPORTED
                else trust_state
            ),
            release_candidate=False,
            requires_review=False,
            reason=verification.reason,
        )
