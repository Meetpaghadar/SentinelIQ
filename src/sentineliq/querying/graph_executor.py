from uuid import UUID

from sqlalchemy.orm import Session

from sentineliq.contracts.query import (
    QueryPath,
    QueryPlan,
    RetrievalStrategy,
)
from sentineliq.querying.executor import PlannedRetrievalExecution
from sentineliq.retrieval.access import RetrievalAccessScope
from sentineliq.retrieval.graph import GraphRetriever
from sentineliq.retrieval.models import RetrievalResult


class GraphRetrievalExecutor:
    def __init__(self) -> None:
        self._retriever = GraphRetriever()

    def execute(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        query: str,
        plan: QueryPlan,
        access_scope: RetrievalAccessScope,
    ) -> PlannedRetrievalExecution:

        if RetrievalStrategy.GRAPH not in plan.strategies:
            raise ValueError("Graph retrieval strategy required")

        if (
            RetrievalStrategy.TEMPORAL in plan.strategies
            or RetrievalStrategy.SQL in plan.strategies
        ):
            raise ValueError("Mixed specialized retrieval is unsupported")

        facts = self._retriever.search(
            session=session,
            tenant_id=tenant_id,
            entity=query,
            access_scope=access_scope,
            max_depth=2,
            limit=plan.top_k,
            match_query=True,
        )

        results = [
            RetrievalResult(
                chunk_id=fact.chunk_id,
                document_id=fact.document_id,
                document_title=fact.document_title,
                document_version_id=fact.version_id,
                version_number=fact.version_number,
                page_number=None,
                content=fact.excerpt,
                similarity=0.0,
                retrieval_method="graph",
            )
            for fact in facts
        ]

        return PlannedRetrievalExecution(
            results=results,
            requested_path=plan.path,
            executed_path=QueryPath.DEEP,
            requested_strategies=plan.strategies,
        )
