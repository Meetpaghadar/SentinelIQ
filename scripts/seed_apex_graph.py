import argparse
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select

from sentineliq.db.session import SessionLocal
from sentineliq.models import (
    Chunk,
    Document,
    DocumentVersion,
    GraphEdge,
    GraphNode,
    ParentChunk,
    Section,
)
from sentineliq.retrieval.access import RetrievalAccessScope
from sentineliq.retrieval.graph import GraphRetriever

SOURCE = "synthetic://apex-financial/compliance-graph"

NODES = {
    "AUD-2026-014": "audit",
    "Payment Gateway": "system",
    "MFA Control": "control",
    "Payments Team": "team",
    "Access Policy": "policy",
}

EDGES = [
    (
        "AUD-2026-014",
        "AUDITS",
        "Payment Gateway",
        "Audit AUD-2026-014 audits the Payment Gateway system.",
    ),
    (
        "AUD-2026-014",
        "ASSESSES",
        "MFA Control",
        "Audit AUD-2026-014 assesses the MFA Control.",
    ),
    (
        "Payment Gateway",
        "OWNED_BY",
        "Payments Team",
        "The Payment Gateway system is owned by the Payments Team.",
    ),
    (
        "MFA Control",
        "SUPPORTED_BY",
        "Access Policy",
        "The MFA Control is supported by the Access Policy.",
    ),
    (
        "Payments Team",
        "OWNS",
        "Access Policy",
        "The Payments Team owns and maintains the Access Policy.",
    ),
]


def seed(tenant_id: UUID) -> UUID:
    with SessionLocal() as session:
        existing = session.scalar(
            select(Document).where(
                Document.tenant_id == tenant_id,
                Document.source_uri == SOURCE,
            )
        )

        if existing is not None:
            print("Graph dataset already exists.")
            return existing.id

        document = Document(
            tenant_id=tenant_id,
            title="Apex Financial Compliance Register",
            source_type="synthetic",
            source_uri=SOURCE,
            classification="public",
        )

        session.add(document)
        session.flush()

        full_text = "\n".join(edge[3] for edge in EDGES)

        version = DocumentVersion(
            document_id=document.id,
            version_number=1,
            content_hash=sha256(full_text.encode()).hexdigest(),
            storage_path=SOURCE,
            mime_type="text/plain",
            status="active",
        )

        session.add(version)
        session.flush()

        nodes = {}

        for name, entity_type in NODES.items():
            node = GraphNode(
                tenant_id=tenant_id,
                name=name,
                entity_type=entity_type,
            )

            session.add(node)
            session.flush()

            nodes[name] = node.id

        for index, (source, relation, target, text) in enumerate(EDGES):
            digest = sha256(text.encode()).hexdigest()

            section = Section(
                document_version_id=version.id,
                section_index=index,
                title=relation,
                content=text,
                content_hash=digest,
            )

            session.add(section)
            session.flush()

            parent = ParentChunk(
                document_version_id=version.id,
                section_id=section.id,
                parent_index=index,
                content=text,
                content_hash=digest,
                page_number=1,
            )

            session.add(parent)
            session.flush()

            chunk = Chunk(
                document_version_id=version.id,
                section_id=section.id,
                parent_chunk_id=parent.id,
                chunk_index=index,
                content=text,
                content_hash=digest,
                page_number=1,
            )

            session.add(chunk)
            session.flush()

            session.add(
                GraphEdge(
                    tenant_id=tenant_id,
                    source_node_id=nodes[source],
                    target_node_id=nodes[target],
                    relationship=relation,
                    evidence_chunk_id=chunk.id,
                )
            )

        session.commit()

        print("Created 5 nodes and 5 evidence-backed edges.")
        print(f"Graph document ID: {document.id}")

        return document.id


def validate(tenant_id: UUID, document_id: UUID) -> None:
    scope = RetrievalAccessScope(
        tenant_id=tenant_id,
        allowed_classifications=frozenset({"public"}),
        allowed_document_ids=frozenset({document_id}),
        policies_resolved=True,
    )

    retriever = GraphRetriever()

    with SessionLocal() as session:

        def search(entity, depth, access_scope=scope):
            return retriever.search(
                session=session,
                tenant_id=tenant_id,
                entity=entity,
                access_scope=access_scope,
                max_depth=depth,
                limit=20,
            )

        one_hop = search("AUD-2026-014", 1)

        assert len(one_hop) == 2
        print("PASS: One-hop audit relationships")

        two_hop = search("AUD-2026-014", 2)

        assert len(two_hop) == 4
        print("PASS: Two-hop traversal")

        assert any(fact.target == "Payments Team" for fact in two_hop)
        print("PASS: Indirect ownership discovery")

        three_hop = search("AUD-2026-014", 3)

        assert len(three_hop) == 5
        print("PASS: Three-hop traversal")

        assert len({fact.edge_id for fact in three_hop}) == 5
        print("PASS: No duplicate edges")

        assert all(
            fact.document_id == document_id and fact.excerpt.strip() and fact.chunk_id is not None
            for fact in three_hop
        )
        print("PASS: Evidence provenance")

        assert not search("Unknown Entity", 2)
        print("PASS: Unknown entity returns no evidence")

        denied_scope = RetrievalAccessScope(
            tenant_id=tenant_id,
            allowed_document_ids=frozenset(),
            policies_resolved=True,
        )

        assert not search("AUD-2026-014", 3, denied_scope)
        print("PASS: Unauthorized graph excluded")

    print("\n8/8 graph database checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant-id", type=UUID, required=True)
    args = parser.parse_args()

    document_id = seed(args.tenant_id)
    validate(args.tenant_id, document_id)
