from dataclasses import replace

import pytest

from sentineliq.contracts.evidence import TrustState
from sentineliq.evidence.citations import (
    ABSTENTION_ANSWER,
    CitationValidator,
)
from sentineliq.evidence.response_policy import (
    CONFLICT_ANSWER,
    PARTIAL_ANSWER,
    VERIFICATION_UNAVAILABLE_ANSWER,
    TrustResponsePolicy,
)
from sentineliq.evidence.verifier import VerificationResult


CANDIDATE = "All employees must use MFA. [1]"


def make_verification(
    trust_state: TrustState,
    *,
    release: bool = False,
    reason: str = "semantic_verification",
    semantic_checked: bool = True,
) -> VerificationResult:
    return VerificationResult(
        trust_state=trust_state,
        release_original=release,
        reason=reason,
        citations=CitationValidator().validate(
            answer=CANDIDATE,
            evidence_count=1,
        ),
        semantic_checked=semantic_checked,
    )


def test_supported_answer_released() -> None:
    result = TrustResponsePolicy().resolve(
        candidate_answer=CANDIDATE,
        verification=make_verification(
            TrustState.SUPPORTED,
            release=True,
        ),
    )

    assert result.answer == CANDIDATE
    assert result.release_candidate is True
    assert result.requires_review is False
    assert result.reason == "verified_answer"


def test_conflicting_answer_requires_review() -> None:
    result = TrustResponsePolicy().resolve(
        candidate_answer=CANDIDATE,
        verification=make_verification(
            TrustState.CONFLICTING,
        ),
    )

    assert result.answer == CONFLICT_ANSWER
    assert result.release_candidate is False
    assert result.requires_review is True
    assert result.trust_state is TrustState.CONFLICTING


def test_partial_answer_requires_review() -> None:
    result = TrustResponsePolicy().resolve(
        candidate_answer=CANDIDATE,
        verification=make_verification(
            TrustState.PARTIALLY_SUPPORTED,
        ),
    )

    assert result.answer == PARTIAL_ANSWER
    assert result.release_candidate is False
    assert result.requires_review is True


@pytest.mark.parametrize(
    "trust_state",
    [
        TrustState.NO_EVIDENCE,
        TrustState.INSUFFICIENT_EVIDENCE,
        TrustState.UNAUTHORIZED,
    ],
)
def test_unavailable_evidence_abstains(
    trust_state: TrustState,
) -> None:
    result = TrustResponsePolicy().resolve(
        candidate_answer=CANDIDATE,
        verification=make_verification(trust_state),
    )

    assert result.answer == ABSTENTION_ANSWER
    assert result.release_candidate is False
    assert result.requires_review is False
    assert result.trust_state is trust_state


@pytest.mark.parametrize(
    "reason",
    [
        "verification_provider_error",
        "invalid_verification_choice",
        "invalid_verification_confidence",
    ],
)
def test_provider_failure_response(reason: str) -> None:
    result = TrustResponsePolicy().resolve(
        candidate_answer=CANDIDATE,
        verification=make_verification(
            TrustState.INSUFFICIENT_EVIDENCE,
            reason=reason,
        ),
    )

    assert result.answer == VERIFICATION_UNAVAILABLE_ANSWER
    assert result.release_candidate is False
    assert result.reason == "verification_unavailable"


@pytest.mark.parametrize(
    "trust_state",
    [
        TrustState.CONFLICTING,
        TrustState.PARTIALLY_SUPPORTED,
        TrustState.INSUFFICIENT_EVIDENCE,
        TrustState.NO_EVIDENCE,
        TrustState.UNAUTHORIZED,
    ],
)
def test_inconsistent_release_flag_cannot_bypass_policy(
    trust_state: TrustState,
) -> None:
    result = TrustResponsePolicy().resolve(
        candidate_answer=CANDIDATE,
        verification=make_verification(
            trust_state,
            release=True,
        ),
    )

    assert result.release_candidate is False
    assert result.answer != CANDIDATE


def test_supported_but_not_releasable() -> None:
    result = TrustResponsePolicy().resolve(
        candidate_answer=CANDIDATE,
        verification=make_verification(
            TrustState.SUPPORTED,
            release=False,
        ),
    )

    assert result.answer == ABSTENTION_ANSWER
    assert result.release_candidate is False
    assert result.trust_state is TrustState.INSUFFICIENT_EVIDENCE


def test_supported_without_semantic_check_is_blocked() -> None:
    result = TrustResponsePolicy().resolve(
        candidate_answer=CANDIDATE,
        verification=make_verification(
            TrustState.SUPPORTED,
            release=True,
            semantic_checked=False,
        ),
    )

    assert result.release_candidate is False
    assert result.answer == ABSTENTION_ANSWER


def test_supported_with_invalid_citations_is_blocked() -> None:
    verification = make_verification(
        TrustState.SUPPORTED,
        release=True,
    )

    verification = replace(
        verification,
        citations=CitationValidator().validate(
            answer="Employees must use MFA. [9]",
            evidence_count=1,
        ),
    )

    result = TrustResponsePolicy().resolve(
        candidate_answer=CANDIDATE,
        verification=verification,
    )

    assert result.release_candidate is False
    assert result.answer == ABSTENTION_ANSWER


def test_empty_candidate_cannot_be_released() -> None:
    result = TrustResponsePolicy().resolve(
        candidate_answer="",
        verification=make_verification(
            TrustState.SUPPORTED,
            release=True,
        ),
    )

    assert result.release_candidate is False
    assert result.answer == ABSTENTION_ANSWER
