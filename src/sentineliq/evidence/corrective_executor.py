from collections.abc import Callable, Sequence
from dataclasses import dataclass
from time import perf_counter
from uuid import UUID

from sentineliq.contracts.evidence import Evidence, TrustState
from sentineliq.evidence.citations import ABSTENTION_ANSWER
from sentineliq.evidence.corrective import CorrectiveRetrievalPolicy
from sentineliq.evidence.engine import EvidenceEngine
from sentineliq.evidence.verifier import (
    EvidenceVerifier,
    VerificationResult,
)
from sentineliq.retrieval.access import RetrievalAccessScope


@dataclass(frozen=True, slots=True)
class CorrectiveExecutionResult:
    answer: str
    evidence: tuple[Evidence, ...]

    initial_verification: VerificationResult
    final_verification: VerificationResult

    attempted: bool
    recovered: bool
    attempts: int

    reason: str
    latency_ms: float


class CorrectiveExecutor:
    def __init__(
        self,
        *,
        verifier: EvidenceVerifier,
    ) -> None:
        self._verifier = verifier
        self._policy = CorrectiveRetrievalPolicy()
        self._engine = EvidenceEngine()

    def execute(
        self,
        *,
        tenant_id: UUID,
        question: str,
        access_scope: RetrievalAccessScope,
        initial_answer: str,
        initial_evidence: Sequence[Evidence],
        initial_verification: VerificationResult,
        retrieve: Callable[
            [str, RetrievalAccessScope],
            Sequence[Evidence],
        ],
        generate: Callable[
            [str, Sequence[Evidence]],
            str,
        ],
        correction_allowed: bool = True,
    ) -> CorrectiveExecutionResult:
        started = perf_counter()

        if access_scope.tenant_id != tenant_id:
            raise PermissionError("Corrective retrieval tenant mismatch")

        if not access_scope.policies_resolved:
            raise PermissionError("Corrective retrieval requires resolved access policies")

        if access_scope.allowed_document_ids is None:
            raise PermissionError("Corrective retrieval requires explicit document authorization")

        self._validate_evidence(
            tenant_id=tenant_id,
            access_scope=access_scope,
            evidence=initial_evidence,
        )

        decision = self._policy.decide(
            verification=initial_verification,
            attempts=0,
            correction_allowed=correction_allowed,
        )

        if not decision.should_retry:
            return CorrectiveExecutionResult(
                answer=(
                    initial_answer if initial_verification.release_original else ABSTENTION_ANSWER
                ),
                evidence=(
                    tuple(initial_evidence)
                    if (
                        initial_verification.release_original
                        and initial_verification.trust_state is TrustState.SUPPORTED
                    )
                    else ()
                ),
                initial_verification=initial_verification,
                final_verification=initial_verification,
                attempted=False,
                recovered=False,
                attempts=0,
                reason=decision.reason,
                latency_ms=self._elapsed_ms(started),
            )

        # Exactly one corrective retrieval invocation.
        corrected_evidence = tuple(retrieve(question, access_scope))

        self._validate_evidence(
            tenant_id=tenant_id,
            access_scope=access_scope,
            evidence=corrected_evidence,
        )

        assessment = self._engine.assess(
            tenant_id=tenant_id,
            evidence=corrected_evidence,
        )

        verified_evidence = assessment.evidence
        initial_passages = {(item.evidence_id, item.excerpt) for item in initial_evidence}

        corrected_passages = {(item.evidence_id, item.excerpt) for item in verified_evidence}

        if not corrected_passages.difference(initial_passages):
            return CorrectiveExecutionResult(
                answer=ABSTENTION_ANSWER,
                evidence=(),
                initial_verification=initial_verification,
                final_verification=initial_verification,
                attempted=True,
                recovered=False,
                attempts=1,
                reason="no_new_evidence",
                latency_ms=self._elapsed_ms(started),
            )

        if assessment.ready_for_verification:
            corrected_answer = generate(
                question,
                verified_evidence,
            )
        else:
            corrected_answer = ABSTENTION_ANSWER

        # Never release a regenerated answer without
        # independently verifying the corrected evidence.
        final_verification = self._verifier.verify(
            tenant_id=tenant_id,
            question=question,
            answer=corrected_answer,
            evidence=verified_evidence,
        )

        recovered = (
            final_verification.release_original
            and final_verification.trust_state is TrustState.SUPPORTED
        )

        return CorrectiveExecutionResult(
            answer=(corrected_answer if recovered else ABSTENTION_ANSWER),
            evidence=(verified_evidence if recovered else ()),
            initial_verification=initial_verification,
            final_verification=final_verification,
            attempted=True,
            recovered=recovered,
            attempts=1,
            reason=("correction_recovered" if recovered else "correction_exhausted"),
            latency_ms=self._elapsed_ms(started),
        )

    @staticmethod
    def _validate_evidence(
        *,
        tenant_id: UUID,
        access_scope: RetrievalAccessScope,
        evidence: Sequence[Evidence],
    ) -> None:
        allowed = access_scope.allowed_document_ids

        if allowed is None:
            raise PermissionError("Missing document authorization")

        for item in evidence:
            if item.tenant_id != tenant_id:
                raise PermissionError("Cross-tenant evidence rejected")

            if not item.authorization_verified:
                raise PermissionError("Unverified evidence authorization")

            if item.document_id is None or item.document_id not in allowed:
                raise PermissionError("Unauthorized evidence document")

    @staticmethod
    def _elapsed_ms(started: float) -> float:
        return (perf_counter() - started) * 1000.0
