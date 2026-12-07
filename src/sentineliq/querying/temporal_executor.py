from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from sentineliq.contracts.knowledge import (
    KnowledgeSnapshot,
    KnowledgeStatus,
)
from sentineliq.contracts.query import (
    QueryPath,
    QueryPlan,
    RetrievalStrategy,
)
from sentineliq.querying.executor import (
    PlannedRetrievalExecution,
    QueryPlanExecutor,
    RetrievalExecutionUnavailable,
)
from sentineliq.querying.temporal import (
    TemporalMode,
    TemporalQueryInterpreter,
    TemporalRequest,
)
from sentineliq.querying.version_resolver import (
    DocumentVersionResolver,
    VersionResolutionError,
)
from sentineliq.retrieval.access import RetrievalAccessScope
from sentineliq.retrieval.models import RetrievalResult

HISTORICAL_STATUSES = frozenset(
    {
        KnowledgeStatus.ACTIVE,
        KnowledgeStatus.SUPERSEDED,
        KnowledgeStatus.EXPIRED,
    }
)


class TemporalExecutionUnavailable(RetrievalExecutionUnavailable):
    pass


class TemporalRetrievalExecutor:
    def __init__(
        self,
        executor: QueryPlanExecutor,
    ) -> None:
        self._executor = executor
        self._interpreter = TemporalQueryInterpreter()
        self._version_resolver = DocumentVersionResolver()

    def execute(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        query: str,
        plan: QueryPlan,
        access_scope: RetrievalAccessScope,
    ) -> PlannedRetrievalExecution:
        self._validate_scope(
            tenant_id=tenant_id,
            access_scope=access_scope,
        )

        if RetrievalStrategy.TEMPORAL not in plan.strategies:
            raise TemporalExecutionUnavailable("Temporal retrieval strategy is required")

        if set(plan.strategies) - {
            RetrievalStrategy.TEMPORAL,
            RetrievalStrategy.HYBRID,
        }:
            raise TemporalExecutionUnavailable("Mixed specialized strategies are not supported")

        request = self._interpreter.interpret(query)

        previous_requested = request.mode is TemporalMode.PREVIOUS

        if request.mode is TemporalMode.UNRESOLVED:
            raise TemporalExecutionUnavailable(request.reason or "Unresolved temporal request")

        now = datetime.now(timezone.utc)

        if request.as_of is not None and request.as_of > now:
            raise TemporalExecutionUnavailable("Future as-of retrieval is not supported")

        if any(period.start > now for period in request.periods):
            raise TemporalExecutionUnavailable("Future temporal periods are not supported")

        # Explicit and previous-version retrieval must
        # resolve document identity before searching.
        if (
            request.mode
            in {
                TemporalMode.VERSION,
                TemporalMode.PREVIOUS,
            }
            or request.version_numbers
        ):
            try:
                resolved = self._version_resolver.resolve(
                    session=session,
                    tenant_id=tenant_id,
                    query=query,
                    access_scope=access_scope,
                    version_numbers=request.version_numbers,
                    previous=(request.mode is TemporalMode.PREVIOUS),
                )

            except VersionResolutionError as exc:
                raise TemporalExecutionUnavailable(
                    "Requested document version could not be resolved"
                ) from exc

            original_ids = access_scope.allowed_document_ids

            if original_ids is None or resolved.document_id not in original_ids:
                raise PermissionError("Resolved document is outside authorized scope")

            access_scope = replace(
                access_scope,
                allowed_document_ids=frozenset({resolved.document_id}),
            )

            request = replace(
                request,
                mode=(
                    TemporalMode.COMPARISON
                    if len(resolved.version_numbers) == 2
                    else TemporalMode.VERSION
                ),
                version_numbers=resolved.version_numbers,
            )

        allowed_document_ids = access_scope.allowed_document_ids

        if allowed_document_ids is None:
            raise PermissionError("Temporal retrieval requires explicit document scope")

        snapshots = self._build_snapshots(
            request=request,
            original=access_scope.snapshot,
        )

        if plan.top_k < len(snapshots):
            raise TemporalExecutionUnavailable("Insufficient retrieval budget for temporal targets")

        base_budget, remainder = divmod(
            plan.top_k,
            len(snapshots),
        )

        candidate_budget, candidate_remainder = divmod(
            plan.candidate_k,
            len(snapshots),
        )

        results: list[RetrievalResult] = []

        seen: dict[tuple[UUID, UUID, UUID], int] = {}

        for index, snapshot in enumerate(snapshots):
            target = self._snapshot_label(snapshot)

            if previous_requested:
                target = f"previous_of_current:{target}"
            budget = base_budget + (1 if index < remainder else 0)

            candidates = candidate_budget + (1 if index < candidate_remainder else 0)

            scoped_access = replace(
                access_scope,
                snapshot=snapshot,
            )

            scoped_plan = replace(
                plan,
                path=QueryPath.NORMAL,
                strategies=(RetrievalStrategy.HYBRID,),
                top_k=budget,
                candidate_k=max(budget, candidates),
                rewrite=False,
                multi_query=False,
                hyde=False,
                rag_fusion=False,
                corrective_retrieval=False,
            )

            execution = self._executor.execute(
                session=session,
                tenant_id=tenant_id,
                query=query,
                plan=scoped_plan,
                access_scope=scoped_access,
            )

            if execution.degraded:
                raise TemporalExecutionUnavailable("Temporal target retrieval was degraded")

            if not execution.results:
                return PlannedRetrievalExecution(
                    results=[],
                    requested_path=plan.path,
                    executed_path=QueryPath.NORMAL,
                    requested_strategies=plan.strategies,
                    degraded=True,
                    degradation_reason=("Required temporal target has no evidence"),
                )

            # Verify all returned results before applying
            # the output budget.
            for item in execution.results:
                if item.document_id not in allowed_document_ids:
                    raise PermissionError("Temporal retrieval returned an unauthorized document")

                if snapshot.version_numbers and item.version_number not in snapshot.version_numbers:
                    raise TemporalExecutionUnavailable(
                        "Retrieved version does not match requested version"
                    )

            for item in execution.results[:budget]:
                key = (
                    item.document_id,
                    item.document_version_id,
                    item.chunk_id,
                )

                if key in seen:
                    existing_index = seen[key]
                    existing = results[existing_index]
                    if (
                        existing.content != item.content
                        or existing.effective_from != item.effective_from
                        or existing.effective_until != item.effective_until
                        or existing.version_status != item.version_status
                        or existing.version_number != item.version_number
                    ):
                        raise TemporalExecutionUnavailable(
                            "Conflicting content or metadata for identical temporal evidence identity"
                        )
                    results[existing_index] = existing.with_updates(
                        temporal_targets=tuple(dict.fromkeys((*existing.temporal_targets, target))),
                    )
                    continue

                seen[key] = len(results)
                results.append(
                    item.with_updates(
                        temporal_targets=(target,),
                        retrieval_method=f"temporal+{item.retrieval_method}",
                    )
                )

        return PlannedRetrievalExecution(
            results=results,
            requested_path=plan.path,
            executed_path=QueryPath.NORMAL,
            requested_strategies=plan.strategies,
        )

    @staticmethod
    def _snapshot_label(snapshot: KnowledgeSnapshot) -> str:
        if snapshot.as_of is not None:
            return f"as_of:{snapshot.as_of.isoformat()}"
        if snapshot.period_start is not None and snapshot.period_end is not None:
            return f"period:{snapshot.period_start.isoformat()}/{snapshot.period_end.isoformat()}"
        if snapshot.version_numbers:
            versions = ",".join(str(n) for n in sorted(snapshot.version_numbers))
            return f"version:{versions}"
        return "current"

    @staticmethod
    def _validate_scope(
        *,
        tenant_id: UUID,
        access_scope: RetrievalAccessScope,
    ) -> None:
        if access_scope.tenant_id != tenant_id:
            raise PermissionError("Temporal retrieval tenant mismatch")

        if not access_scope.policies_resolved:
            raise PermissionError("Temporal retrieval requires resolved access policies")

        if access_scope.allowed_document_ids is None:
            raise PermissionError("Temporal retrieval requires explicit document scope")

        snapshot = access_scope.snapshot

        if (
            snapshot.as_of is not None
            or snapshot.period_start is not None
            or snapshot.period_end is not None
            or snapshot.version_numbers
        ):
            raise TemporalExecutionUnavailable("Existing temporal constraints cannot be replaced")

    @staticmethod
    def _build_snapshots(
        *,
        request: TemporalRequest,
        original: KnowledgeSnapshot,
    ) -> tuple[KnowledgeSnapshot, ...]:
        if request.mode is TemporalMode.CURRENT:
            return (original,)

        if request.mode is TemporalMode.AS_OF:
            if request.as_of is None:
                raise TemporalExecutionUnavailable("Missing historical timestamp")

            return (
                replace(
                    original,
                    as_of=request.as_of,
                    statuses=HISTORICAL_STATUSES,
                ),
            )

        if (
            request.mode
            in {
                TemporalMode.VERSION,
                TemporalMode.COMPARISON,
            }
            and request.version_numbers
        ):
            expected_versions = 2 if request.mode is TemporalMode.COMPARISON else 1

            if len(request.version_numbers) != expected_versions:
                raise TemporalExecutionUnavailable("Invalid requested version count")

            return tuple(
                replace(
                    original,
                    version_numbers=frozenset({number}),
                    statuses=HISTORICAL_STATUSES,
                )
                for number in request.version_numbers
            )

        if request.mode in {
            TemporalMode.PERIOD,
            TemporalMode.COMPARISON,
        }:
            expected_periods = 2 if request.mode is TemporalMode.COMPARISON else 1

            if len(request.periods) != expected_periods:
                raise TemporalExecutionUnavailable("Invalid temporal target count")

            return tuple(
                replace(
                    original,
                    period_start=period.start,
                    period_end=min(period.end, datetime.now(timezone.utc)),
                    statuses=HISTORICAL_STATUSES,
                )
                for period in request.periods
            )

        raise TemporalExecutionUnavailable(request.reason or "Unresolved temporal request")
