from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from sentineliq.contracts.query import (
    QueryPath,
    QueryPlan,
    RetrievalStrategy,
)
from sentineliq.retrieval.access import (
    RetrievalAccessScope,
)
from sentineliq.retrieval.models import (
    RetrievalResult,
)


class RetrievalExecutionUnavailable(RuntimeError):
    pass


class RetrievalBackend(Protocol):
    def search_hybrid(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        query: str,
        limit: int,
        access_scope: RetrievalAccessScope,
        candidate_k: int | None = None,
    ) -> list[RetrievalResult]: ...

    def search(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        query: str,
        limit: int,
        access_scope: RetrievalAccessScope,
        candidate_k: int | None = None,
        rerank: bool = True,
        parent_expansion: bool = True,
    ) -> list[RetrievalResult]: ...


@dataclass(frozen=True, slots=True)
class PlannedRetrievalExecution:
    results: list[RetrievalResult]

    requested_path: QueryPath
    executed_path: QueryPath

    requested_strategies: tuple[
        RetrievalStrategy,
        ...,
    ]

    degraded: bool = False
    degradation_reason: str | None = None


class QueryPlanExecutor:
    def __init__(
        self,
        retrieval_service: RetrievalBackend,
    ) -> None:
        self._retrieval_service = retrieval_service

    def execute(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        query: str,
        plan: QueryPlan,
        access_scope: RetrievalAccessScope,
        variant_queries: tuple[str, ...] = (),
    ) -> PlannedRetrievalExecution:
        if access_scope.tenant_id != tenant_id:
            raise ValueError("Retrieval access scope tenant does not match requested tenant")

        self._validate_plan(plan)

        unavailable_strategies = self._unavailable_strategies(
            plan,
        )

        executable_strategies = tuple(
            strategy for strategy in plan.strategies if strategy not in unavailable_strategies
        )

        if not executable_strategies:
            raise RetrievalExecutionUnavailable(
                "Query plan contains no currently executable retrieval strategy"
            )

        degradation_reason = self._degradation_reason(
            unavailable_strategies,
        )

        if variant_queries:
            execution = self._execute_multi(
                session=session,
                tenant_id=tenant_id,
                query=query,
                plan=plan,
                access_scope=access_scope,
                variant_queries=variant_queries,
            )

            return self._apply_degradation(
                execution,
                degradation_reason=degradation_reason,
            )

        if RetrievalStrategy.GRAPH in unavailable_strategies:
            execution = self._execute_full(
                session=session,
                tenant_id=tenant_id,
                query=query,
                plan=plan,
                access_scope=access_scope,
            )

            return self._apply_degradation(
                execution,
                degradation_reason=degradation_reason,
                executed_path=QueryPath.NORMAL,
            )

        if (
            RetrievalStrategy.SQL in unavailable_strategies
            or RetrievalStrategy.TEMPORAL in unavailable_strategies
        ):
            execution = self._execute_full(
                session=session,
                tenant_id=tenant_id,
                query=query,
                plan=plan,
                access_scope=access_scope,
            )

            return self._apply_degradation(
                execution,
                degradation_reason=degradation_reason,
                executed_path=QueryPath.NORMAL,
            )

        if plan.path is QueryPath.FAST:
            if plan.rerank or plan.parent_expansion:
                return self._execute_full(
                    session=session,
                    tenant_id=tenant_id,
                    query=query,
                    plan=plan,
                    access_scope=access_scope,
                )

            return self._execute_fast(
                session=session,
                tenant_id=tenant_id,
                query=query,
                plan=plan,
                access_scope=access_scope,
            )

        if plan.path in {
            QueryPath.NORMAL,
            QueryPath.DEEP,
        }:
            return self._execute_full(
                session=session,
                tenant_id=tenant_id,
                query=query,
                plan=plan,
                access_scope=access_scope,
            )

        if plan.path is QueryPath.FALLBACK:
            return self._execute_fallback(
                session=session,
                tenant_id=tenant_id,
                query=query,
                plan=plan,
                access_scope=access_scope,
            )

        raise RetrievalExecutionUnavailable("Unsupported query path")

    def _execute_fast(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        query: str,
        plan: QueryPlan,
        access_scope: RetrievalAccessScope,
    ) -> PlannedRetrievalExecution:
        results = self._retrieval_service.search_hybrid(
            session=session,
            tenant_id=tenant_id,
            query=query,
            limit=plan.top_k,
            access_scope=access_scope,
            candidate_k=plan.candidate_k,
        )

        return PlannedRetrievalExecution(
            results=results,
            requested_path=plan.path,
            executed_path=QueryPath.FAST,
            requested_strategies=plan.strategies,
        )

    def _execute_full(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        query: str,
        plan: QueryPlan,
        access_scope: RetrievalAccessScope,
    ) -> PlannedRetrievalExecution:
        results = self._retrieval_service.search(
            session=session,
            tenant_id=tenant_id,
            query=query,
            limit=plan.top_k,
            access_scope=access_scope,
            candidate_k=plan.candidate_k,
            rerank=plan.rerank,
            parent_expansion=plan.parent_expansion,
        )

        return PlannedRetrievalExecution(
            results=results,
            requested_path=plan.path,
            executed_path=plan.path,
            requested_strategies=plan.strategies,
        )

    def _execute_fallback(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        query: str,
        plan: QueryPlan,
        access_scope: RetrievalAccessScope,
    ) -> PlannedRetrievalExecution:
        results = self._retrieval_service.search(
            session=session,
            tenant_id=tenant_id,
            query=query,
            limit=plan.top_k,
            access_scope=access_scope,
            candidate_k=plan.candidate_k,
            rerank=plan.rerank,
            parent_expansion=plan.parent_expansion,
        )

        return PlannedRetrievalExecution(
            results=results,
            requested_path=plan.path,
            executed_path=QueryPath.NORMAL,
            requested_strategies=plan.strategies,
            degraded=True,
            degradation_reason=("Fallback path executed using the stable hybrid retrieval path."),
        )

    def _execute_multi(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        query: str,
        plan: QueryPlan,
        access_scope: RetrievalAccessScope,
        variant_queries: tuple[str, ...],
    ) -> PlannedRetrievalExecution:
        search_multi = getattr(
            self._retrieval_service,
            "search_multi",
            None,
        )

        if search_multi is None:
            return self._execute_full(
                session=session,
                tenant_id=tenant_id,
                query=query,
                plan=plan,
                access_scope=access_scope,
            )

        fusion = "rrf" if plan.rag_fusion else "merge"

        results = search_multi(
            session,
            tenant_id,
            list(variant_queries),
            original_query=query,
            limit=plan.top_k,
            access_scope=access_scope,
            candidate_k=plan.candidate_k,
            fusion=fusion,
            rerank=plan.rerank,
            parent_expansion=plan.parent_expansion,
        )

        return PlannedRetrievalExecution(
            results=results,
            requested_path=plan.path,
            executed_path=plan.path,
            requested_strategies=plan.strategies,
        )

    @staticmethod
    def _unavailable_strategies(
        plan: QueryPlan,
    ) -> tuple[RetrievalStrategy, ...]:
        unavailable = {
            RetrievalStrategy.TEMPORAL,
            RetrievalStrategy.GRAPH,
            RetrievalStrategy.SQL,
        }

        return tuple(strategy for strategy in plan.strategies if strategy in unavailable)

    @staticmethod
    def _degradation_reason(
        unavailable_strategies: tuple[
            RetrievalStrategy,
            ...,
        ],
    ) -> str | None:
        if not unavailable_strategies:
            return None

        names = ", ".join(strategy.value for strategy in unavailable_strategies)

        return (
            f"Retrieval strategies unavailable: {names}; "
            "used the stable document hybrid retrieval path."
        )

    @staticmethod
    def _apply_degradation(
        execution: PlannedRetrievalExecution,
        *,
        degradation_reason: str | None,
        executed_path: QueryPath | None = None,
    ) -> PlannedRetrievalExecution:
        if degradation_reason is None:
            return execution

        return PlannedRetrievalExecution(
            results=execution.results,
            requested_path=execution.requested_path,
            executed_path=(executed_path if executed_path is not None else execution.executed_path),
            requested_strategies=(execution.requested_strategies),
            degraded=True,
            degradation_reason=degradation_reason,
        )

    @staticmethod
    def _validate_plan(
        plan: QueryPlan,
    ) -> None:
        recognized = {
            RetrievalStrategy.DENSE,
            RetrievalStrategy.SPARSE,
            RetrievalStrategy.HYBRID,
            RetrievalStrategy.TEMPORAL,
            RetrievalStrategy.GRAPH,
            RetrievalStrategy.SQL,
        }

        unknown = set(plan.strategies) - recognized

        if unknown:
            raise RetrievalExecutionUnavailable(
                f"Query plan contains unsupported strategies: {unknown}"
            )
