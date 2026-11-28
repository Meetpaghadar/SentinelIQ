import pytest

from sentineliq.contracts.evidence import TrustState
from sentineliq.evidence.citations import CitationValidator
from sentineliq.evidence.corrective import CorrectiveRetrievalPolicy
from sentineliq.evidence.verifier import VerificationResult


def make_verification(
    trust_state: TrustState,
    reason: str = "semantic_verification",
    answer: str = "Employees must use MFA. [1]",
) -> VerificationResult:
    citations = CitationValidator().validate(
        answer=answer,
        evidence_count=1,
    )

    return VerificationResult(
        trust_state=trust_state,
        release_original=(trust_state is TrustState.SUPPORTED),
        reason=reason,
        citations=citations,
    )


@pytest.mark.parametrize(
    ("trust_state", "expected"),
    [
        (TrustState.SUPPORTED, False),
        (TrustState.PARTIALLY_SUPPORTED, True),
        (TrustState.INSUFFICIENT_EVIDENCE, True),
        (TrustState.NO_EVIDENCE, True),
        (TrustState.CONFLICTING, False),
        (TrustState.UNAUTHORIZED, False),
    ],
)
def test_correction_by_trust_state(
    trust_state: TrustState,
    expected: bool,
) -> None:
    result = CorrectiveRetrievalPolicy().decide(
        verification=make_verification(trust_state),
    )

    assert result.should_retry is expected


@pytest.mark.parametrize(
    "reason",
    [
        "verification_provider_error",
        "invalid_verification_choice",
        "invalid_verification_confidence",
        "low_verification_confidence",
    ],
)
def test_unreliable_verification_does_not_retry(
    reason: str,
) -> None:
    result = CorrectiveRetrievalPolicy().decide(
        verification=make_verification(
            TrustState.INSUFFICIENT_EVIDENCE,
            reason=reason,
        ),
    )

    assert result.should_retry is False
    assert result.reason == "verification_unreliable"


def test_correction_budget_exhausted() -> None:
    result = CorrectiveRetrievalPolicy().decide(
        verification=make_verification(
            TrustState.INSUFFICIENT_EVIDENCE,
        ),
        attempts=1,
    )

    assert result.should_retry is False
    assert result.reason == "correction_budget_exhausted"


def test_correction_disabled() -> None:
    result = CorrectiveRetrievalPolicy().decide(
        verification=make_verification(
            TrustState.INSUFFICIENT_EVIDENCE,
        ),
        correction_allowed=False,
    )

    assert result.should_retry is False
    assert result.reason == "correction_disabled"


def test_invalid_citations_do_not_trigger_retrieval() -> None:
    result = CorrectiveRetrievalPolicy().decide(
        verification=make_verification(
            TrustState.INSUFFICIENT_EVIDENCE,
            reason="invalid_citation_numbers",
            answer="Employees must use MFA. [9]",
        ),
    )

    assert result.should_retry is False
    assert result.reason == "structural_citation_failure"


def test_candidate_abstention_can_trigger_retrieval() -> None:
    result = CorrectiveRetrievalPolicy().decide(
        verification=make_verification(
            TrustState.INSUFFICIENT_EVIDENCE,
            reason="candidate_abstention",
            answer=(
                "The available sources do not provide enough information to answer this question."
            ),
        ),
    )

    assert result.should_retry is True
    assert result.reason == "candidate_abstained"


def test_negative_attempt_count_rejected() -> None:
    with pytest.raises(ValueError):
        CorrectiveRetrievalPolicy().decide(
            verification=make_verification(
                TrustState.INSUFFICIENT_EVIDENCE,
            ),
            attempts=-1,
        )
