from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from sentineliq.models import (
    Chunk,
    Document,
    DocumentVersion,
    GraphEdge,
    GraphNode,
)
from sentineliq.retrieval.access import (
    RetrievalAccessScope,
    build_access_predicates,
    build_version_predicates,
)


@dataclass(frozen=True, slots=True)
class GraphFact:
    edge_id: UUID
    source: str
    relationship: str
    target: str
    depth: int

    document_id: UUID
    document_title: str
    version_id: UUID
    version_number: int
    chunk_id: UUID

    excerpt: str


class GraphRetriever:
    def search(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        entity: str,
        access_scope: RetrievalAccessScope,
        max_depth: int = 2,
        limit: int = 20,
        match_query: bool = False,
    ) -> list[GraphFact]:

        if access_scope.tenant_id != tenant_id:
            raise PermissionError("Graph tenant mismatch")

        if not access_scope.policies_resolved or access_scope.allowed_document_ids is None:
            raise PermissionError("Graph retrieval requires resolved document scope")

        if not 1 <= max_depth <= 3:
            raise ValueError("Graph depth must be between 1 and 3")

        if not 1 <= limit <= 50:
            raise ValueError("Graph limit must be between 1 and 50")

        if not entity.strip():
            raise ValueError("Entity cannot be empty")

        if not access_scope.allowed_document_ids:
            return []

        source = aliased(GraphNode)
        target = aliased(GraphNode)

        # Every traversed edge must have authorized,
        # lifecycle-eligible document evidence.
        base_statement = (
            select(
                GraphEdge.id.label("edge_id"),
                source.name.label("source_name"),
                target.name.label("target_name"),
                source.id.label("source_id"),
                target.id.label("target_id"),
                GraphEdge.relationship,
                Document.id.label("document_id"),
                Document.title.label("document_title"),
                DocumentVersion.id.label("version_id"),
                DocumentVersion.version_number,
                Chunk.id.label("chunk_id"),
                Chunk.content,
            )
            .select_from(GraphEdge)
            .join(source, GraphEdge.source_node_id == source.id)
            .join(target, GraphEdge.target_node_id == target.id)
            .join(Chunk, GraphEdge.evidence_chunk_id == Chunk.id)
            .join(
                DocumentVersion,
                Chunk.document_version_id == DocumentVersion.id,
            )
            .join(
                Document,
                DocumentVersion.document_id == Document.id,
            )
            .where(
                GraphEdge.tenant_id == tenant_id,
                source.tenant_id == tenant_id,
                target.tenant_id == tenant_id,
                *build_access_predicates(access_scope),
                *build_version_predicates(access_scope),
            )
        )

        results: list[GraphFact] = []
        visited_edges: set[UUID] = set()
        visited_nodes: set[UUID] = set()
        frontier: set[UUID] = set()

        for depth in range(1, max_depth + 1):
            if depth == 1:
                normalized = entity.strip().lower()

                if match_query:

                    def normalize_text(value):
                        return func.concat(
                            " ",
                            func.trim(
                                func.regexp_replace(
                                    func.lower(value),
                                    "[^a-z0-9]+",
                                    " ",
                                    "g",
                                )
                            ),
                            " ",
                        )

                    predicate = or_(
                        func.strpos(
                            normalize_text(entity),
                            normalize_text(source.name),
                        )
                        > 0,
                        func.strpos(
                            normalize_text(entity),
                            normalize_text(target.name),
                        )
                        > 0,
                    )
                else:
                    predicate = or_(
                        func.lower(source.name) == normalized,
                        func.lower(target.name) == normalized,
                    )

            else:
                if not frontier:
                    break

                predicate = or_(
                    source.id.in_(frontier),
                    target.id.in_(frontier),
                )

            statement = base_statement.where(predicate)

            if visited_edges:
                statement = statement.where(GraphEdge.id.not_in(visited_edges))

            statement = statement.order_by(GraphEdge.id).limit(limit - len(results))

            rows = session.execute(statement).mappings().all()

            next_frontier: set[UUID] = set()

            for row in rows:
                visited_edges.add(row["edge_id"])

                for node_id in (
                    row["source_id"],
                    row["target_id"],
                ):
                    if node_id not in visited_nodes:
                        next_frontier.add(node_id)

                results.append(
                    GraphFact(
                        edge_id=row["edge_id"],
                        source=row["source_name"],
                        relationship=row["relationship"],
                        target=row["target_name"],
                        depth=depth,
                        document_id=row["document_id"],
                        document_title=row["document_title"],
                        version_id=row["version_id"],
                        version_number=row["version_number"],
                        chunk_id=row["chunk_id"],
                        excerpt=row["content"],
                    )
                )

            visited_nodes.update(next_frontier)
            frontier = next_frontier

            if len(results) >= limit:
                break

        return results
