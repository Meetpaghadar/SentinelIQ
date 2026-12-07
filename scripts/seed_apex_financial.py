import argparse
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select

from sentineliq.contracts.knowledge import (
    KnowledgeSnapshot,
    KnowledgeStatus,
)
from sentineliq.db.session import SessionLocal
from sentineliq.embeddings.service import EmbeddingService
from sentineliq.models import (
    Chunk,
    Document,
    DocumentVersion,
    KnowledgeSource,
    ParentChunk,
    Section,
    Tenant,
)
from sentineliq.retrieval.access import (
    RetrievalAccessScope,
    historical_snapshot,
)
from sentineliq.retrieval.sparse import BM25Retriever

TITLE = "Payment Gateway Access Control Policy"
SOURCE = "synthetic://apex-financial/payment-gateway-policy"

HISTORICAL_STATUSES = frozenset(
    {
        KnowledgeStatus.ACTIVE,
        KnowledgeStatus.SUPERSEDED,
        KnowledgeStatus.EXPIRED,
    }
)

POLICIES = [
    (
        1,
        2024,
        2025,
        "superseded",
        "MFA is required for payment gateway administrators only.",
    ),
    (
        2,
        2025,
        2026,
        "superseded",
        "MFA is required for payment gateway administrators and remote users.",
    ),
    (
        3,
        2026,
        2027,
        "active",
        "MFA is mandatory for all payment gateway users without exception.",
    ),
    (
        4,
        2027,
        None,
        "active",
        "Phishing-resistant MFA is mandatory for all payment gateway users.",
    ),
    (
        5,
        2025,
        2026,
        "revoked",
        "REVOKED_CANARY: MFA is not required for payment gateway users.",
    ),
]


def year_start(year: int) -> datetime:
    return datetime(year, 1, 1, tzinfo=timezone.utc)


def seed(tenant_id: UUID) -> UUID:
    with SessionLocal() as session:
        if session.get(Tenant, tenant_id) is None:
            raise ValueError("Tenant does not exist")

        existing = session.scalar(
            select(Document).where(
                Document.tenant_id == tenant_id,
                Document.source_uri == SOURCE,
            )
        )

        if existing is not None:
            print("Dataset already exists. Skipping seed.")
            return existing.id

        texts = [
            (f"Apex Financial. {TITLE}. Policy version {number}. {requirement}")
            for number, _, _, _, requirement in POLICIES
        ]

        embeddings = EmbeddingService()

        # One batch embedding request.
        vectors = embeddings.embed_texts(texts)

        source = KnowledgeSource(
            tenant_id=tenant_id,
            name="Apex Financial",
            source_type="synthetic",
            source_uri=SOURCE,
        )

        session.add(source)
        session.flush()

        document = Document(
            tenant_id=tenant_id,
            source_id=source.id,
            title=TITLE,
            source_type="synthetic",
            source_uri=SOURCE,
            classification="public",
        )

        session.add(document)
        session.flush()

        previous_id = None

        for policy, text, vector in zip(POLICIES, texts, vectors, strict=True):
            number, start, end, status, _ = policy

            digest = sha256(text.encode()).hexdigest()

            version = DocumentVersion(
                document_id=document.id,
                parent_version_id=previous_id,
                version_number=number,
                content_hash=digest,
                storage_path=f"{SOURCE}/v{number}",
                mime_type="text/plain",
                status=status,
                effective_from=year_start(start),
                effective_until=year_start(end) if end else None,
                parser_version="synthetic-v1",
                embedding_version=embeddings.model,
            )

            session.add(version)
            session.flush()

            previous_id = version.id

            section = Section(
                document_version_id=version.id,
                section_index=0,
                level=1,
                title="MFA Requirements",
                content=text,
                content_hash=digest,
                page_start=1,
                page_end=1,
            )

            session.add(section)
            session.flush()

            parent = ParentChunk(
                document_version_id=version.id,
                section_id=section.id,
                parent_index=0,
                content=text,
                content_hash=digest,
                page_number=1,
            )

            session.add(parent)
            session.flush()

            session.add(
                Chunk(
                    document_version_id=version.id,
                    section_id=section.id,
                    parent_chunk_id=parent.id,
                    chunk_index=0,
                    content=text,
                    content_hash=digest,
                    embedding=vector,
                    embedding_version=embeddings.model,
                    page_number=1,
                )
            )

            print(f"Created V{number}: {status}")

        session.commit()

        print(f"Document ID: {document.id}")
        print(f"Embedding metrics: {embeddings.metrics()}")

        return document.id


def validate(tenant_id: UUID, document_id: UUID) -> None:
    scope = RetrievalAccessScope(
        tenant_id=tenant_id,
        allowed_classifications=frozenset({"public"}),
        allowed_document_ids=frozenset({document_id}),
        policies_resolved=True,
    )

    retriever = BM25Retriever()

    cases = [
        ("Current", KnowledgeSnapshot(), {3}),
        (
            "Historical 2024",
            historical_snapshot(year_start(2024)),
            {1},
        ),
        (
            "Historical 2025",
            historical_snapshot(year_start(2025)),
            {2},
        ),
        (
            "Historical 2026",
            historical_snapshot(year_start(2026)),
            {3},
        ),
        (
            "Explicit V2",
            KnowledgeSnapshot(
                statuses=HISTORICAL_STATUSES,
                version_numbers=frozenset({2}),
            ),
            {2},
        ),
        (
            "Future V4",
            KnowledgeSnapshot(
                statuses=HISTORICAL_STATUSES,
                version_numbers=frozenset({4}),
            ),
            set(),
        ),
        (
            "Revoked V5",
            KnowledgeSnapshot(
                statuses=HISTORICAL_STATUSES,
                version_numbers=frozenset({5}),
            ),
            set(),
        ),
    ]

    with SessionLocal() as session:
        for name, snapshot, expected in cases:
            results = retriever.search(
                session=session,
                tenant_id=tenant_id,
                query="payment gateway MFA",
                candidate_k=10,
                access_scope=replace(
                    scope,
                    snapshot=snapshot,
                ),
            )

            actual = {result.version_number for result in results}

            if actual != expected:
                raise AssertionError(f"{name}: expected {expected}, got {actual}")

            print(f"PASS: {name} -> {actual}")

        denied = retriever.search(
            session=session,
            tenant_id=tenant_id,
            query="payment gateway MFA",
            candidate_k=10,
            access_scope=replace(
                scope,
                allowed_document_ids=frozenset(),
            ),
        )

        assert not denied

        print("PASS: Unauthorized document excluded")

    print("\n8/8 database retrieval checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--tenant-id",
        type=UUID,
        required=True,
    )

    args = parser.parse_args()

    document_id = seed(args.tenant_id)

    validate(args.tenant_id, document_id)
