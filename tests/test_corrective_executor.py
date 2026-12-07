from unittest.mock import Mock
from uuid import uuid4

import pytest

from sentineliq.contracts.evidence import Evidence, TrustState
from sentineliq.contracts.retrieval import RetrievalStrategy
from sentineliq.evidence.citations import (
    ABSTENTION_ANSWER,
    CitationValidator,
)
from sentineliq.evidence.corrective_executor import CorrectiveExecutor
from sentineliq.evidence.verifier import VerificationResult
from sentineliq.retrieval.access import RetrievalAccessScope

TENANT_ID = uuid4()
DOCUMENT_ID = uuid4()

QUESTION = "Is MFA mandatory?"
ANSWER = "Employees must use MFA. [1]"


def make_scope() -> RetrievalAccessScope:
    return RetrievalAccessScope(
        tenant_id=TENANT_ID,
        allowed_document_ids=frozenset({DOCUMENT_ID}),
        policies_resolved=True,
    )


def make_evidence(
    *,
    tenant_id=TENANT_ID,
    document_id=DOCUMENT_ID,
    authorized=True,
) -> Evidence:
    return Evidence(
        evidence_id=str(uuid4()),
        tenant_id=tenant_id,
        document_id=document_id,
        version_id=uuid4(),
        chunk_id=uuid4(),
        excerpt="Employees must use MFA.",
        retrieval_method=RetrievalStrategy.HYBRID,
        authorization_verified=authorized,
    )


def make_verification(
    trust_state: TrustState,
    reason: str = "semantic_verification",
) -> VerificationResult:
    return VerificationResult(
        trust_state=trust_state,
        release_original=(trust_state is TrustState.SUPPORTED),
        reason=reason,
        citations=CitationValidator().validate(
            answer=ANSWER,
            evidence_count=1,
        ),
    )


def execute(
    *,
    initial_state=TrustState.INSUFFICIENT_EVIDENCE,
    initial_reason="semantic_verification",
    corrected_state=TrustState.SUPPORTED,
    corrected_evidence=None,
    correction_allowed=True,
    scope=None,
):
    verifier = Mock()

    verifier.verify.return_value = make_verification(
        corrected_state,
    )

    retrieve = Mock(
        return_value=([make_evidence()] if corrected_evidence is None else corrected_evidence)
    )

    generate = Mock(return_value=ANSWER)

    access_scope = scope or make_scope()

    result = CorrectiveExecutor(
        verifier=verifier,
    ).execute(
        tenant_id=TENANT_ID,
        question=QUESTION,
        access_scope=access_scope,
        initial_answer=ANSWER,
        initial_evidence=[make_evidence()],
        initial_verification=make_verification(
            initial_state,
            initial_reason,
        ),
        retrieve=retrieve,
        generate=generate,
        correction_allowed=correction_allowed,
    )

    return (
        result,
        retrieve,
        generate,
        verifier,
        access_scope,
    )


def test_successful_correction():
    result, retrieve, generate, verifier, scope = execute()

    assert result.attempted is True
    assert result.recovered is True
    assert result.attempts == 1
    assert result.answer == ANSWER
    assert result.reason == "correction_recovered"

    retrieve.assert_called_once_with(
        QUESTION,
        scope,
    )

    generate.assert_called_once()
    verifier.verify.assert_called_once()


def test_failed_correction_abstains():
    result, retrieve, generate, verifier, _ = execute(
        corrected_state=TrustState.INSUFFICIENT_EVIDENCE,
    )

    assert result.attempts == 1
    assert result.recovered is False
    assert result.answer == ABSTENTION_ANSWER
    assert result.evidence == ()

    retrieve.assert_called_once()
    generate.assert_called_once()
    verifier.verify.assert_called_once()


def test_supported_answer_does_not_retry():
    result, retrieve, generate, verifier, _ = execute(
        initial_state=TrustState.SUPPORTED,
    )

    assert result.answer == ANSWER
    assert result.attempts == 0
    assert result.attempted is False

    retrieve.assert_not_called()
    generate.assert_not_called()
    verifier.verify.assert_not_called()


def test_conflict_does_not_retry():
    result, retrieve, generate, verifier, _ = execute(
        initial_state=TrustState.CONFLICTING,
    )

    assert result.answer == ABSTENTION_ANSWER
    assert result.attempts == 0

    assert result.final_verification.trust_state is TrustState.CONFLICTING

    retrieve.assert_not_called()
    generate.assert_not_called()
    verifier.verify.assert_not_called()


def test_provider_error_does_not_retry():
    result, retrieve, generate, verifier, _ = execute(
        initial_reason="verification_provider_error",
    )

    assert result.attempts == 0
    assert result.answer == ABSTENTION_ANSWER

    retrieve.assert_not_called()
    generate.assert_not_called()
    verifier.verify.assert_not_called()


def test_disabled_correction():
    result, retrieve, generate, verifier, _ = execute(
        correction_allowed=False,
    )

    assert result.attempts == 0

    retrieve.assert_not_called()
    generate.assert_not_called()
    verifier.verify.assert_not_called()


def test_empty_corrective_retrieval():
    result, retrieve, generate, verifier, _ = execute(
        corrected_evidence=[],
        corrected_state=TrustState.NO_EVIDENCE,
    )

    assert result.attempted is True
    assert result.attempts == 1
    assert result.recovered is False
    assert result.answer == ABSTENTION_ANSWER
    assert result.reason == "no_new_evidence"
    assert result.evidence == ()
    assert result.final_verification is result.initial_verification

    retrieve.assert_called_once()
    generate.assert_not_called()
    verifier.verify.assert_not_called()


def test_cross_tenant_evidence_rejected():
    with pytest.raises(
        PermissionError,
        match="Cross-tenant",
    ):
        execute(
            corrected_evidence=[make_evidence(tenant_id=uuid4())],
        )


def test_unauthorized_document_rejected():
    with pytest.raises(
        PermissionError,
        match="Unauthorized evidence document",
    ):
        execute(
            corrected_evidence=[make_evidence(document_id=uuid4())],
        )


def test_unverified_authorization_rejected():
    with pytest.raises(
        PermissionError,
        match="Unverified evidence authorization",
    ):
        execute(
            corrected_evidence=[make_evidence(authorized=False)],
        )


def test_unresolved_access_scope_rejected():
    scope = RetrievalAccessScope(
        tenant_id=TENANT_ID,
        policies_resolved=False,
    )

    with pytest.raises(
        PermissionError,
        match="resolved access policies",
    ):
        execute(scope=scope)


def test_cross_tenant_scope_rejected():
    scope = RetrievalAccessScope(
        tenant_id=uuid4(),
        policies_resolved=True,
        allowed_document_ids=frozenset({DOCUMENT_ID}),
    )

    with pytest.raises(
        PermissionError,
        match="tenant mismatch",
    ):
        execute(scope=scope)


def test_missing_document_allowlist_rejected():
    scope = RetrievalAccessScope(
        tenant_id=TENANT_ID,
        policies_resolved=True,
        allowed_document_ids=None,
    )

    with pytest.raises(
        PermissionError,
        match="explicit document authorization",
    ):
        execute(scope=scope)


def test_corrected_conflict_is_not_released():
    result, retrieve, generate, verifier, _ = execute(
        corrected_state=TrustState.CONFLICTING,
    )

    assert result.attempts == 1
    assert result.recovered is False
    assert result.answer == ABSTENTION_ANSWER

    assert result.final_verification.trust_state is TrustState.CONFLICTING

    retrieve.assert_called_once()
    generate.assert_called_once()
    verifier.verify.assert_called_once()
