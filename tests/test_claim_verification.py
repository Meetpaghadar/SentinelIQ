from unittest.mock import Mock
from uuid import uuid4

import pytest

from sentineliq.contracts.evidence import (
    Evidence,
    TrustState,
)
from sentineliq.contracts.retrieval import (
    RetrievalStrategy,
)
from sentineliq.decision.contracts import ChoiceDecision
from sentineliq.evidence.citations import ABSTENTION_ANSWER
from sentineliq.evidence.verifier import EvidenceVerifier


TENANT_ID = uuid4()

DOCUMENT_ID = uuid4()


def make_evidence(
    excerpt: str,
    *,
    tenant_id=TENANT_ID,
    authorized=True,
) -> Evidence:
    return Evidence(
        evidence_id=str(uuid4()),
        tenant_id=tenant_id,
        document_id=DOCUMENT_ID,
        version_id=uuid4(),
        chunk_id=uuid4(),
        excerpt=excerpt,
        retrieval_method=RetrievalStrategy.HYBRID,
        authorization_verified=authorized,
    )


def make_decision(
    choice="supported",
    confidence=0.95,
) -> ChoiceDecision:
    return ChoiceDecision(
        choice=choice,
        confidence=confidence,
        probabilities={choice: confidence},
    )


def make_verifier(*decisions):
    provider = Mock()

    provider.choose.side_effect = list(decisions)

    verifier = EvidenceVerifier(
        decision_provider=provider,
    )

    return verifier, provider


def test_supported_claim():
    verifier, provider = make_verifier(make_decision())

    evidence = make_evidence("All employees must use MFA.")

    audit = verifier.audit_claims(
        tenant_id=TENANT_ID,
        answer="MFA is mandatory. [1]",
        evidence=[evidence],
    )

    assert audit.total_claims == 1

    assert audit.supported_claims == 1

    assert audit.all_extracted_claims_supported

    assert audit.extraction_complete is False

    assert audit.api_calls == 1

    assert audit.claims[0].evidence_ids == (evidence.evidence_id,)

    provider.choose.assert_called_once()


def test_mixed_claim_verdicts():
    verifier, provider = make_verifier(
        make_decision("supported"),
        make_decision("insufficient_evidence"),
    )

    audit = verifier.audit_claims(
        tenant_id=TENANT_ID,
        answer=("MFA is mandatory. [1] Passwords expire every 90 days. [2]"),
        evidence=[
            make_evidence("MFA is mandatory."),
            make_evidence("Passwords expire every 180 days."),
        ],
    )

    assert audit.total_claims == 2

    assert audit.supported_claims == 1

    assert not audit.all_extracted_claims_supported

    assert audit.claims[1].trust_state is TrustState.INSUFFICIENT_EVIDENCE

    assert provider.choose.call_count == 2


def test_claim_only_receives_cited_evidence():
    verifier, provider = make_verifier(make_decision())

    first = make_evidence("Passwords expire every 90 days.")

    second = make_evidence("MFA is mandatory.")

    verifier.audit_claims(
        tenant_id=TENANT_ID,
        answer="MFA is mandatory. [2]",
        evidence=[
            first,
            second,
        ],
    )

    state = provider.choose.call_args.kwargs["state"]

    assert len(state["evidence"]) == 1

    assert state["evidence"][0]["citation_number"] == 2

    assert state["evidence"][0]["evidence_id"] == second.evidence_id


def test_uncited_claim_does_not_call_provider():
    verifier, provider = make_verifier()

    audit = verifier.audit_claims(
        tenant_id=TENANT_ID,
        answer="MFA is mandatory.",
        evidence=[make_evidence("MFA is mandatory.")],
    )

    assert audit.api_calls == 0

    assert audit.total_claims == 1

    assert audit.claims[0].reason == "uncited_claim"

    assert not audit.all_extracted_claims_supported

    provider.choose.assert_not_called()


def test_invalid_citations_block_audit():
    verifier, provider = make_verifier()

    audit = verifier.audit_claims(
        tenant_id=TENANT_ID,
        answer="MFA is mandatory. [9]",
        evidence=[make_evidence("MFA is mandatory.")],
    )

    assert audit.api_calls == 0

    assert not audit.all_extracted_claims_supported

    provider.choose.assert_not_called()


def test_malformed_citations_block_audit():
    verifier, provider = make_verifier()

    audit = verifier.audit_claims(
        tenant_id=TENANT_ID,
        answer="MFA is mandatory. [1, 2]",
        evidence=[
            make_evidence("MFA is mandatory."),
            make_evidence("MFA is required."),
        ],
    )

    assert audit.api_calls == 0

    provider.choose.assert_not_called()


def test_claim_budget_enforced():
    verifier, provider = make_verifier(make_decision())

    audit = verifier.audit_claims(
        tenant_id=TENANT_ID,
        answer=("MFA is mandatory. [1] Training is required. [2]"),
        evidence=[
            make_evidence("MFA is mandatory."),
            make_evidence("Training is required."),
        ],
        max_claims=1,
    )

    assert audit.api_calls == 1

    assert audit.total_claims == 2

    assert audit.budget_exhausted

    assert audit.claims[1].reason == "claim_budget_exhausted"

    assert not audit.all_extracted_claims_supported

    provider.choose.assert_called_once()


def test_low_confidence_claim_is_not_supported():
    verifier, _ = make_verifier(
        make_decision(
            "supported",
            0.35,
        )
    )

    audit = verifier.audit_claims(
        tenant_id=TENANT_ID,
        answer="MFA is mandatory. [1]",
        evidence=[make_evidence("MFA is mandatory.")],
    )

    assert audit.claims[0].trust_state is TrustState.INSUFFICIENT_EVIDENCE

    assert audit.claims[0].reason == "low_verification_confidence"


def test_conflicting_claim():
    verifier, _ = make_verifier(
        make_decision(
            "conflicting",
            0.70,
        )
    )

    audit = verifier.audit_claims(
        tenant_id=TENANT_ID,
        answer="MFA is mandatory. [1] [2]",
        evidence=[
            make_evidence("MFA is mandatory."),
            make_evidence("MFA is optional."),
        ],
    )

    assert audit.claims[0].trust_state is TrustState.CONFLICTING

    assert not audit.all_extracted_claims_supported


def test_provider_failure_is_safe():
    verifier, provider = make_verifier(RuntimeError("Provider unavailable"))

    audit = verifier.audit_claims(
        tenant_id=TENANT_ID,
        answer="MFA is mandatory. [1]",
        evidence=[make_evidence("MFA is mandatory.")],
    )

    assert audit.api_calls == 1

    assert audit.claims[0].reason == "verification_provider_error"

    assert not audit.all_extracted_claims_supported

    provider.choose.assert_called_once()


def test_abstention_has_no_claim_calls():
    verifier, provider = make_verifier()

    audit = verifier.audit_claims(
        tenant_id=TENANT_ID,
        answer=ABSTENTION_ANSWER,
        evidence=[],
    )

    assert audit.total_claims == 0

    assert audit.api_calls == 0

    provider.choose.assert_not_called()


def test_cross_tenant_evidence_is_rejected():
    verifier, provider = make_verifier()

    with pytest.raises(PermissionError):
        verifier.audit_claims(
            tenant_id=TENANT_ID,
            answer="MFA is mandatory. [1]",
            evidence=[
                make_evidence(
                    "MFA is mandatory.",
                    tenant_id=uuid4(),
                )
            ],
        )

    provider.choose.assert_not_called()


def test_unverified_evidence_is_rejected():
    verifier, provider = make_verifier()

    with pytest.raises(PermissionError):
        verifier.audit_claims(
            tenant_id=TENANT_ID,
            answer="MFA is mandatory. [1]",
            evidence=[
                make_evidence(
                    "MFA is mandatory.",
                    authorized=False,
                )
            ],
        )

    provider.choose.assert_not_called()


@pytest.mark.parametrize(
    "budget",
    [0, -1, 21, True],
)
def test_invalid_claim_budget(budget):
    verifier, provider = make_verifier()

    with pytest.raises(ValueError):
        verifier.audit_claims(
            tenant_id=TENANT_ID,
            answer="MFA is mandatory.",
            evidence=[],
            max_claims=budget,
        )

    provider.choose.assert_not_called()
