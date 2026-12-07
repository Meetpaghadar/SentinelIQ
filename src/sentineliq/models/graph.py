from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, ForeignKeyConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from sentineliq.db.base import Base


class GraphNode(Base):
    __tablename__ = "graph_nodes"

    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "name", "entity_type"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"),
        index=True,
    )

    name: Mapped[str] = mapped_column(String(500))

    entity_type: Mapped[str] = mapped_column(String(50))


class GraphEdge(Base):
    __tablename__ = "graph_edges"

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "source_node_id"],
            ["graph_nodes.tenant_id", "graph_nodes.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "target_node_id"],
            ["graph_nodes.tenant_id", "graph_nodes.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "tenant_id",
            "source_node_id",
            "target_node_id",
            "relationship",
            "evidence_chunk_id",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"),
        index=True,
    )

    source_node_id: Mapped[UUID] = mapped_column(index=True)

    target_node_id: Mapped[UUID] = mapped_column(index=True)

    relationship: Mapped[str] = mapped_column(String(100))

    evidence_chunk_id: Mapped[UUID] = mapped_column(
        ForeignKey("chunks.id", ondelete="CASCADE"),
        index=True,
    )
