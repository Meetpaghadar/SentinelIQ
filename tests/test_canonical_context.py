from uuid import UUID, uuid4

import pytest

from sentineliq.evidence.adapter import (
    EvidenceAuthorizationError,
)
from sentineliq.rag.context import ContextAssembler
from sentineliq.retrieval.access import RetrievalAccessScope
from sentineliq.retrieval.models import RetrievalResult


TENANT_ID = uuid4()
DOCUMENT_ID = uuid4()
VERSION_ID = uuid4()


def make_scope() -> RetrievalAccessScope:
    return RetrievalAccessScope(
        tenant_id=TENANT_ID,
        allowed_classifications=frozenset(
            {"internal"},
        ),
        allowed_document_ids=frozenset(
            {DOCUMENT_ID},
        ),
        policies_resolved=True,
    )


def make_result(
    *,
    content: str = "Employees must use MFA.",
    document_id: UUID = DOCUMENT_ID,
    chunk_id: UUID | None = None,
) -> RetrievalResult:
    return RetrievalResult(
        chunk_id=chunk_id or uuid4(),
        document_id=document_id,
        document_title="Security Policy",
        document_version_id=VERSION_ID,
        version_number=1,
        page_number=1,
        content=content,
        similarity=0.9,
        retrieval_method="hybrid",
    )


def test_canonical_context_preserves_order() -> None:
    results = [
        make_result(content="MFA is mandatory."),
        make_result(content="Logs are retained for 365 days."),
        make_result(content="Annual audits are required."),
    ]

    context = ContextAssembler().assemble_authorized(
        results=results,
        tenant_id=TENANT_ID,
        access_scope=make_scope(),
    )

    assert len(context.items) == 3

    assert [item.number for item in context.items] == [1, 2, 3]

    assert [item.excerpt for item in context.evidence] == [result.content for result in results]


def test_duplicate_removed_before_numbering() -> None:
    first = make_result(
        content="MFA is mandatory.",
    )

    second = make_result(
        content="Annual audits are required.",
    )

    context = ContextAssembler().assemble_authorized(
        results=[first, first, second],
        tenant_id=TENANT_ID,
        access_scope=make_scope(),
    )

    assert len(context.items) == 2

    assert [item.number for item in context.items] == [1, 2]

    assert context.evidence[0].excerpt == first.content
    assert context.evidence[1].excerpt == second.content


def test_blank_passage_removed_before_numbering() -> None:
    context = ContextAssembler().assemble_authorized(
        results=[
            make_result(content=" "),
            make_result(content="MFA is mandatory."),
        ],
        tenant_id=TENANT_ID,
        access_scope=make_scope(),
    )

    assert len(context.items) == 1
    assert context.items[0].number == 1
    assert context.evidence[0].excerpt == "MFA is mandatory."


def test_generation_and_verification_use_same_evidence() -> None:
    context = ContextAssembler().assemble_authorized(
        results=[
            make_result(content="MFA is mandatory."),
            make_result(content="Annual audits are required."),
        ],
        tenant_id=TENANT_ID,
        access_scope=make_scope(),
    )

    for item, evidence in zip(
        context.items,
        context.evidence,
        strict=True,
    ):
        assert item.evidence == evidence
        assert evidence.excerpt in item.rendered
        assert item.rendered.startswith(f"[{item.number}]\n")


def test_document_provenance_preserved() -> None:
    result = make_result()

    context = ContextAssembler().assemble_authorized(
        results=[result],
        tenant_id=TENANT_ID,
        access_scope=make_scope(),
    )

    evidence = context.evidence[0]

    assert evidence.document_id == result.document_id
    assert evidence.version_id == result.document_version_id
    assert evidence.chunk_id == result.chunk_id
    assert evidence.page_number == result.page_number

    assert evidence.provenance["document_title"] == result.document_title

    assert evidence.authorization_verified is True


def test_unauthorized_document_rejected() -> None:
    with pytest.raises(EvidenceAuthorizationError):
        ContextAssembler().assemble_authorized(
            results=[
                make_result(document_id=uuid4()),
            ],
            tenant_id=TENANT_ID,
            access_scope=make_scope(),
        )


def test_cross_tenant_scope_rejected() -> None:
    with pytest.raises(EvidenceAuthorizationError):
        ContextAssembler().assemble_authorized(
            results=[make_result()],
            tenant_id=uuid4(),
            access_scope=make_scope(),
        )


def test_unresolved_scope_rejected() -> None:
    scope = RetrievalAccessScope(
        tenant_id=TENANT_ID,
        policies_resolved=False,
    )

    with pytest.raises(EvidenceAuthorizationError):
        ContextAssembler().assemble_authorized(
            results=[make_result()],
            tenant_id=TENANT_ID,
            access_scope=scope,
        )


def test_empty_retrieval_produces_empty_context() -> None:
    context = ContextAssembler().assemble_authorized(
        results=[],
        tenant_id=TENANT_ID,
        access_scope=make_scope(),
    )

    assert context.text == ""
    assert context.items == ()
    assert context.evidence == ()


def test_corrective_evidence_can_be_assembled() -> None:
    assembler = ContextAssembler()

    original = assembler.assemble_authorized(
        results=[
            make_result(content="MFA is mandatory."),
            make_result(content="Annual audits are required."),
        ],
        tenant_id=TENANT_ID,
        access_scope=make_scope(),
    )

    corrected = assembler.assemble_evidence(
        tenant_id=TENANT_ID,
        evidence=original.evidence,
    )

    assert corrected.text == original.text
    assert corrected.evidence == original.evidence
    assert corrected.items == original.items


def test_legacy_assembly_remains_compatible() -> None:
    result = make_result()

    context = ContextAssembler().assemble(
        [result],
    )

    assert len(context.items) == 1
    assert context.items[0].number == 1
    assert context.items[0].result == result
    assert result.content in context.text
