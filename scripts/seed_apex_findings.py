import argparse
from datetime import date, timedelta
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select

from sentineliq.db.session import SessionLocal
from sentineliq.models import (
    AuditFinding,
    Chunk,
    Document,
    DocumentVersion,
    ParentChunk,
    Section,
)

SOURCE = "synthetic://apex-financial/audit-findings"


def seed(tenant_id: UUID) -> None:
    today = date.today()

    findings = [
        (
            "F001",
            "Missing administrator MFA",
            "critical",
            "open",
            "Payments Team",
            today - timedelta(days=10),
        ),
        (
            "F002",
            "Incomplete access reviews",
            "high",
            "open",
            "Security Team",
            today - timedelta(days=5),
        ),
        (
            "F003",
            "Incomplete audit logging",
            "high",
            "open",
            "Payments Team",
            today + timedelta(days=10),
        ),
        (
            "F004",
            "Outdated security documentation",
            "medium",
            "closed",
            "Compliance Team",
            today - timedelta(days=3),
        ),
        (
            "F005",
            "Missing evidence labels",
            "low",
            "closed",
            "Compliance Team",
            today + timedelta(days=15),
        ),
    ]

    with SessionLocal() as session:
        existing = session.scalar(
            select(Document).where(
                Document.tenant_id == tenant_id,
                Document.source_uri == SOURCE,
            )
        )

        if existing is not None:
            print("Findings dataset already exists.")
            print(f"Document ID: {existing.id}")
            return

        document = Document(
            tenant_id=tenant_id,
            title="Apex Financial Audit Findings Register",
            source_type="synthetic",
            source_uri=SOURCE,
            classification="public",
        )

        session.add(document)
        session.flush()

        passages = [
            (
                f"Finding {code}; "
                "audit AUD-2026-014; "
                f"title {title}; "
                f"severity {severity}; "
                f"status {status}; "
                f"owner {owner}; "
                f"due {due.isoformat()}."
            )
            for code, title, severity, status, owner, due in findings
        ]

        version = DocumentVersion(
            document_id=document.id,
            version_number=1,
            content_hash=sha256("\n".join(passages).encode()).hexdigest(),
            storage_path=SOURCE,
            mime_type="text/plain",
            status="active",
        )

        session.add(version)
        session.flush()

        for index, (finding, passage) in enumerate(zip(findings, passages, strict=True)):
            code, title, severity, status, owner, due = finding
            digest = sha256(passage.encode()).hexdigest()

            section = Section(
                document_version_id=version.id,
                section_index=index,
                title=code,
                content=passage,
                content_hash=digest,
            )

            session.add(section)
            session.flush()

            parent = ParentChunk(
                document_version_id=version.id,
                section_id=section.id,
                parent_index=index,
                content=passage,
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
                content=passage,
                content_hash=digest,
                page_number=1,
            )

            session.add(chunk)
            session.flush()

            session.add(
                AuditFinding(
                    tenant_id=tenant_id,
                    finding_code=code,
                    audit_code="AUD-2026-014",
                    title=title,
                    severity=severity,
                    status=status,
                    owner=owner,
                    due_date=due,
                    evidence_chunk_id=chunk.id,
                )
            )

        session.commit()

        print("Created 5 structured audit findings.")
        print(f"Document ID: {document.id}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant-id", type=UUID, required=True)
    args = parser.parse_args()
    seed(args.tenant_id)
