from dataclasses import replace
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest

from sentineliq.contracts.evidence import (
    Evidence,
    TrustState,
)
from sentineliq.contracts.query import RetrievalStrategy
from sentineliq.decision.contracts import (
    ChoiceDecision,
    DecisionUsage,
)
from sentineliq.evidence import (
    EvidenceAuthorizationError,
    EvidenceVerifier,
)
from sentineliq.evidence.citations import (
    ABSTENTION_ANSWER,
)


def _evidence(
    tenant_id: UUID,
) -> Evidence:
    return Evidence(
        evidence_id=str(uuid4()),
        tenant_id=tenant_id,
        excerpt="All employees must use MFA.",
        retrieval_method=RetrievalStrategy.HYBRID,
        document_id=uuid4(),
        version_id=uuid4(),
        chunk_id=uuid4(),
        authorization_verified=True,
    )


def _provider(
    choice: str = "supported",
    confidence: float = 0.99,
) -> MagicMock:
    provider = MagicMock()

    provider.choose.return_value = ChoiceDecision(
        choice=choice,
        confidence=confidence,
        probabilities={
            choice: confidence,
        },
        usage=DecisionUsage(
            model="jev-test",
            input_tokens=400,
            output_tokens=40,
            latency_ms=1000.0,
        ),
    )

    return provider


@pytest.mark.parametrize(
    ("choice", "trust_state", "release"),
    [
        (
            "supported",
            TrustState.SUPPORTED,
            True,
        ),
        (
            "partially_supported",
            TrustState.PARTIALLY_SUPPORTED,
            False,
        ),
        (
            "conflicting",
            TrustState.CONFLICTING,
            False,
        ),
        (
            "insufficient_evidence",
            TrustState.INSUFFICIENT_EVIDENCE,
            False,
        ),
    ],
)
def test_semantic_classification(
    choice: str,
    trust_state: TrustState,
    release: bool,
) -> None:
    tenant_id = uuid4()
    provider = _provider(choice)

    result = EvidenceVerifier(
        decision_provider=provider,
    ).verify(
        tenant_id=tenant_id,
        question="Is MFA mandatory?",
        answer="Employees must use MFA. [1]",
        evidence=[_evidence(tenant_id)],
    )

    assert result.trust_state is trust_state
    assert result.release_original is release

    assert result.semantic_checked is True
    assert result.api_calls == 1

    provider.choose.assert_called_once()


def test_invalid_citations_skip_provider() -> None:
    tenant_id = uuid4()
    provider = _provider()

    result = EvidenceVerifier(
        decision_provider=provider,
    ).verify(
        tenant_id=tenant_id,
        question="Is MFA mandatory?",
        answer="Employees must use MFA. [9]",
        evidence=[_evidence(tenant_id)],
    )

    assert result.release_original is False
    assert result.api_calls == 0
    assert result.semantic_checked is False
    assert result.reason == "invalid_citation_numbers"

    provider.choose.assert_not_called()


def test_no_evidence_skips_provider() -> None:
    provider = _provider()

    result = EvidenceVerifier(
        decision_provider=provider,
    ).verify(
        tenant_id=uuid4(),
        question="Is MFA mandatory?",
        answer="Employees must use MFA. [1]",
        evidence=[],
    )

    assert result.trust_state is TrustState.NO_EVIDENCE
    assert result.release_original is False
    assert result.api_calls == 0

    provider.choose.assert_not_called()


@pytest.mark.parametrize(
    "has_evidence",
    [True, False],
)
def test_abstention_skips_provider(
    has_evidence: bool,
) -> None:
    tenant_id = uuid4()
    provider = _provider()

    evidence = [_evidence(tenant_id)] if has_evidence else []

    result = EvidenceVerifier(
        decision_provider=provider,
    ).verify(
        tenant_id=tenant_id,
        question="What is the travel policy?",
        answer=ABSTENTION_ANSWER,
        evidence=evidence,
    )

    assert result.release_original is True
    assert result.api_calls == 0

    assert result.trust_state is (
        TrustState.INSUFFICIENT_EVIDENCE if has_evidence else TrustState.NO_EVIDENCE
    )

    provider.choose.assert_not_called()


def test_provider_failure_blocks_answer() -> None:
    tenant_id = uuid4()
    provider = _provider()

    provider.choose.side_effect = RuntimeError("Provider unavailable")

    result = EvidenceVerifier(
        decision_provider=provider,
    ).verify(
        tenant_id=tenant_id,
        question="Is MFA mandatory?",
        answer="Employees must use MFA. [1]",
        evidence=[_evidence(tenant_id)],
    )

    assert result.release_original is False
    assert result.api_calls == 1
    assert result.reason == "verification_provider_error"

    assert result.trust_state is (TrustState.INSUFFICIENT_EVIDENCE)


def test_low_confidence_blocks_answer() -> None:
    tenant_id = uuid4()
    provider = _provider(
        "supported",
        confidence=0.3,
    )

    result = EvidenceVerifier(
        decision_provider=provider,
    ).verify(
        tenant_id=tenant_id,
        question="Is MFA mandatory?",
        answer="Employees must use MFA. [1]",
        evidence=[_evidence(tenant_id)],
    )

    assert result.release_original is False
    assert result.reason == "low_verification_confidence"
    assert result.confidence == 0.3


def test_invalid_choice_blocks_answer() -> None:
    tenant_id = uuid4()
    provider = _provider("invalid_choice")

    result = EvidenceVerifier(
        decision_provider=provider,
    ).verify(
        tenant_id=tenant_id,
        question="Is MFA mandatory?",
        answer="Employees must use MFA. [1]",
        evidence=[_evidence(tenant_id)],
    )

    assert result.release_original is False
    assert result.reason == "invalid_verification_choice"


@pytest.mark.parametrize(
    "confidence",
    [
        -0.1,
        1.1,
        float("nan"),
        float("inf"),
    ],
)
def test_invalid_confidence_blocks_answer(
    confidence: float,
) -> None:
    tenant_id = uuid4()
    provider = _provider(
        confidence=confidence,
    )

    result = EvidenceVerifier(
        decision_provider=provider,
    ).verify(
        tenant_id=tenant_id,
        question="Is MFA mandatory?",
        answer="Employees must use MFA. [1]",
        evidence=[_evidence(tenant_id)],
    )

    assert result.release_original is False
    assert result.confidence is None

    assert result.reason == ("invalid_verification_confidence")


def test_unauthorized_evidence_never_reaches_provider() -> None:
    tenant_id = uuid4()
    provider = _provider()

    item = replace(
        _evidence(tenant_id),
        authorization_verified=False,
    )

    with pytest.raises(EvidenceAuthorizationError):
        EvidenceVerifier(
            decision_provider=provider,
        ).verify(
            tenant_id=tenant_id,
            question="Is MFA mandatory?",
            answer="Employees must use MFA. [1]",
            evidence=[item],
        )

    provider.choose.assert_not_called()


def test_cross_tenant_evidence_never_reaches_provider() -> None:
    provider = _provider()

    with pytest.raises(EvidenceAuthorizationError):
        EvidenceVerifier(
            decision_provider=provider,
        ).verify(
            tenant_id=uuid4(),
            question="Is MFA mandatory?",
            answer="Employees must use MFA. [1]",
            evidence=[_evidence(uuid4())],
        )

    provider.choose.assert_not_called()


def test_duplicate_evidence_cannot_change_citation_mapping() -> None:
    tenant_id = uuid4()
    provider = _provider()

    item = _evidence(tenant_id)

    with pytest.raises(
        ValueError,
        match="deduplicated",
    ):
        EvidenceVerifier(
            decision_provider=provider,
        ).verify(
            tenant_id=tenant_id,
            question="Is MFA mandatory?",
            answer="Employees must use MFA. [2]",
            evidence=[item, item],
        )

    provider.choose.assert_not_called()


def test_usage_metadata_is_preserved() -> None:
    tenant_id = uuid4()
    provider = _provider()

    result = EvidenceVerifier(
        decision_provider=provider,
    ).verify(
        tenant_id=tenant_id,
        question="Is MFA mandatory?",
        answer="Employees must use MFA. [1]",
        evidence=[_evidence(tenant_id)],
    )

    assert result.api_calls == 1
    assert result.usage is not None

    assert result.usage.model == "jev-test"
    assert result.usage.input_tokens == 400
    assert result.usage.output_tokens == 40

    assert result.latency_ms >= 0


def test_provider_receives_stable_citation_numbers() -> None:
    tenant_id = uuid4()
    provider = _provider()

    first = _evidence(tenant_id)

    second = replace(
        _evidence(tenant_id),
        excerpt="Administrators require security keys.",
    )

    EvidenceVerifier(
        decision_provider=provider,
    ).verify(
        tenant_id=tenant_id,
        question="What are the security requirements?",
        answer=("Employees require MFA. [1] Administrators require security keys. [2]"),
        evidence=[first, second],
    )

    state = provider.choose.call_args.kwargs["state"]

    assert state["evidence"][0]["citation_number"] == 1
    assert state["evidence"][1]["citation_number"] == 2

    assert state["evidence"][0]["excerpt"] == first.excerpt
    assert state["evidence"][1]["excerpt"] == second.excerpt
