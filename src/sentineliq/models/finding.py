from datetime import date
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from sentineliq.db.base import Base


class AuditFinding(Base):
    __tablename__ = "audit_findings"

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "finding_code",
            "evidence_chunk_id",
        ),
        CheckConstraint(
            "severity IN ('critical', 'high', 'medium', 'low')",
            name="ck_finding_severity",
        ),
        CheckConstraint(
            "status IN ('open', 'closed')",
            name="ck_finding_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"),
        index=True,
    )

    finding_code: Mapped[str] = mapped_column(String(50))

    audit_code: Mapped[str] = mapped_column(String(50))

    title: Mapped[str] = mapped_column(String(500))

    severity: Mapped[str] = mapped_column(
        String(20),
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        index=True,
    )

    owner: Mapped[str] = mapped_column(String(200))

    due_date: Mapped[date] = mapped_column(index=True)

    evidence_chunk_id: Mapped[UUID] = mapped_column(
        ForeignKey("chunks.id", ondelete="CASCADE"),
        index=True,
    )
