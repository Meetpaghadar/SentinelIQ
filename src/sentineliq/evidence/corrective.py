from dataclasses import dataclass

from sentineliq.contracts.evidence import TrustState
from sentineliq.evidence.verifier import VerificationResult

MAX_CORRECTIVE_ATTEMPTS = 1


@dataclass(frozen=True, slots=True)
class CorrectionDecision:
    should_retry: bool
    reason: str


class CorrectiveRetrievalPolicy:
    def decide(
        self,
        *,
        verification: VerificationResult,
        attempts: int = 0,
        correction_allowed: bool = True,
    ) -> CorrectionDecision:
        if attempts < 0:
            raise ValueError("attempts cannot be negative")

        if not correction_allowed:
            return CorrectionDecision(
                should_retry=False,
                reason="correction_disabled",
            )

        if attempts >= MAX_CORRECTIVE_ATTEMPTS:
            return CorrectionDecision(
                should_retry=False,
                reason="correction_budget_exhausted",
            )

        if verification.trust_state is TrustState.UNAUTHORIZED:
            return CorrectionDecision(
                should_retry=False,
                reason="unauthorized_evidence",
            )

        if verification.trust_state is TrustState.CONFLICTING:
            return CorrectionDecision(
                should_retry=False,
                reason="unresolved_evidence_conflict",
            )

        if verification.trust_state is TrustState.SUPPORTED:
            return CorrectionDecision(
                should_retry=False,
                reason="answer_already_supported",
            )

        if verification.reason in {
            "verification_provider_error",
            "invalid_verification_choice",
            "invalid_verification_confidence",
            "low_verification_confidence",
        }:
            return CorrectionDecision(
                should_retry=False,
                reason="verification_unreliable",
            )

        if verification.trust_state is TrustState.NO_EVIDENCE:
            return CorrectionDecision(
                should_retry=True,
                reason="missing_evidence",
            )

        if verification.reason == "candidate_abstention":
            return CorrectionDecision(
                should_retry=True,
                reason="candidate_abstained",
            )

        if not verification.citations.passed:
            return CorrectionDecision(
                should_retry=False,
                reason="structural_citation_failure",
            )

        if verification.trust_state in {
            TrustState.PARTIALLY_SUPPORTED,
            TrustState.INSUFFICIENT_EVIDENCE,
        }:
            return CorrectionDecision(
                should_retry=True,
                reason="insufficient_claim_support",
            )

        return CorrectionDecision(
            should_retry=False,
            reason="correction_not_applicable",
        )
