from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

from sentineliq.contracts.evidence import (
    Evidence,
    TrustState,
)
from sentineliq.contracts.query import (
    QueryPath,
    QueryPlan,
    RetrievalStrategy,
)
from sentineliq.decision.contracts import ChoiceDecision
from sentineliq.evidence.verifier import (
    TEMPORAL_VERIFICATION_INSTRUCTIONS,
    VERIFICATION_INSTRUCTIONS,
    EvidenceVerifier,
)
from sentineliq.querying.executor import (
    PlannedRetrievalExecution,
)
from sentineliq.querying.temporal_executor import (
    TemporalRetrievalExecutor,
)
from sentineliq.rag.context import ContextAssembler
from sentineliq.retrieval.access import (
    RetrievalAccessScope,
)
from sentineliq.retrieval.models import RetrievalResult

TENANT_ID = uuid4()
DOCUMENT_ID = uuid4()
VERSION_ID = uuid4()

START = datetime(2024, 1, 1, tzinfo=timezone.utc)

END = datetime(2025, 1, 1, tzinfo=timezone.utc)


def make_evidence(
    temporal: bool = True,
) -> Evidence:
    return Evidence(
        evidence_id=str(uuid4()),
        tenant_id=TENANT_ID,
        document_id=DOCUMENT_ID,
        version_id=VERSION_ID,
        chunk_id=uuid4(),
        excerpt="MFA is required for administrators.",
        retrieval_method=(RetrievalStrategy.TEMPORAL if temporal else RetrievalStrategy.HYBRID),
        authorization_verified=True,
        provenance={
            "document_title": "Payment Gateway Access Control Policy",
            "version_number": 1,
            "effective_from": START.isoformat(),
            "effective_until": END.isoformat(),
            "version_status": "superseded",
            "temporal_targets": (("period:2024",) if temporal else ()),
        },
    )


def make_verifier():
    provider = Mock()

    provider.choose.return_value = ChoiceDecision(
        choice="supported",
        confidence=0.95,
        probabilities={"supported": 0.95},
    )

    return (
        EvidenceVerifier(
            decision_provider=provider,
        ),
        provider,
    )


def test_temporal_context_contains_validity():
    context = ContextAssembler().assemble_evidence(
        tenant_id=TENANT_ID,
        evidence=[make_evidence()],
    )

    assert START.isoformat() in context.text

    assert END.isoformat() in context.text

    assert "superseded" in context.text

    assert "period:2024" in context.text

    assert "Effective until (exclusive)" in context.text

    assert str(DOCUMENT_ID) in context.text


def test_normal_context_unchanged():
    context = ContextAssembler().assemble_evidence(
        tenant_id=TENANT_ID,
        evidence=[make_evidence(temporal=False)],
    )

    assert "Effective from:" not in context.text

    assert "Temporal targets:" not in context.text


def test_verifier_receives_temporal_metadata():
    verifier, provider = make_verifier()

    result = verifier.verify(
        tenant_id=TENANT_ID,
        question="What was the MFA policy in 2024?",
        answer="MFA was required for administrators. [1]",
        evidence=[make_evidence()],
    )

    assert result.trust_state is TrustState.SUPPORTED

    assert result.api_calls == 1

    kwargs = provider.choose.call_args.kwargs

    assert TEMPORAL_VERIFICATION_INSTRUCTIONS in kwargs["instructions"]

    source = kwargs["state"]["evidence"][0]

    assert source["effective_from"] == START.isoformat()

    assert source["effective_until"] == END.isoformat()

    assert source["version_status"] == "superseded"

    assert source["document_id"] == str(DOCUMENT_ID)

    assert source["temporal_targets"] == ("period:2024",)


def test_normal_verification_prompt_preserved():
    verifier, provider = make_verifier()

    verifier.verify(
        tenant_id=TENANT_ID,
        question="What is the MFA requirement?",
        answer="MFA is required for administrators. [1]",
        evidence=[make_evidence(temporal=False)],
    )

    kwargs = provider.choose.call_args.kwargs

    assert kwargs["instructions"] == VERIFICATION_INSTRUCTIONS

    provider.choose.assert_called_once()


def test_shared_evidence_preserves_both_temporal_targets():
    shared = RetrievalResult(
        chunk_id=uuid4(),
        document_id=DOCUMENT_ID,
        document_title="Payment Gateway Access Control Policy",
        document_version_id=VERSION_ID,
        version_number=1,
        page_number=1,
        content="MFA is mandatory.",
        similarity=0.9,
        retrieval_method="dense+bm25",
        effective_from=START,
        version_status="active",
    )

    backend = Mock()

    backend.execute.return_value = PlannedRetrievalExecution(
        results=[shared],
        requested_path=QueryPath.NORMAL,
        executed_path=QueryPath.NORMAL,
        requested_strategies=(RetrievalStrategy.HYBRID,),
    )

    executor = TemporalRetrievalExecutor(backend)

    result = executor.execute(
        session=Mock(),
        tenant_id=TENANT_ID,
        query="Compare policy in 2024 and 2026",
        plan=QueryPlan(
            path=QueryPath.DEEP,
            strategies=(
                RetrievalStrategy.TEMPORAL,
                RetrievalStrategy.HYBRID,
            ),
            top_k=5,
            candidate_k=40,
        ),
        access_scope=RetrievalAccessScope(
            tenant_id=TENANT_ID,
            allowed_document_ids=frozenset({DOCUMENT_ID}),
            policies_resolved=True,
        ),
    )

    assert len(result.results) == 1

    evidence = result.results[0]

    assert len(evidence.temporal_targets) == 2

    assert "2024" in evidence.temporal_targets[0]

    assert "2026" in evidence.temporal_targets[1]

    assert evidence.retrieval_method.startswith("temporal+")

    assert backend.execute.call_count == 2

    assert shared.temporal_targets == ()
