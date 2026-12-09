import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Engine, func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from sentineliq.contracts.query import QueryPath, QueryPlan, RetrievalStrategy
from sentineliq.models import AuditFinding, Chunk, Document, DocumentVersion
from sentineliq.querying.executor import PlannedRetrievalExecution
from sentineliq.retrieval.access import (
    RetrievalAccessScope,
    build_access_predicates,
    build_version_predicates,
)
from sentineliq.retrieval.models import RetrievalResult

MAX_SQL_ROWS = 20


class SQLExecutionUnavailable(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class FindingQuery:
    operation: str
    status: str | None = None
    severity: str | None = None
    overdue: bool = False
    audit_code: str | None = None


class FindingQueryInterpreter:
    @staticmethod
    def interpret(question: str) -> FindingQuery:
        normalized = " ".join(question.casefold().split()).rstrip(" ?.")

        audit_code = None

        audit_match = re.search(
            r" for audit (aud-\d{4}-\d{3,12})$",
            normalized,
        )

        if audit_match:
            audit_code = audit_match.group(1).upper()
            normalized = normalized[: audit_match.start()]

        pattern = (
            r"(how many|count|list|show) "
            r"(?:(open|closed) )?"
            r"(?:(critical|high|medium|low) )?"
            r"(?:(overdue) )?"
            r"(?:audit )?findings"
            r"(?: are there| are open| are closed|"
            r" are critical| by severity)?"
        )

        match = re.fullmatch(pattern, normalized)

        if match is None:
            raise SQLExecutionUnavailable("Unsupported structured query")

        operation, status, severity, overdue = match.groups()

        if normalized.endswith(" are open"):
            if status not in {None, "open"}:
                raise SQLExecutionUnavailable("Conflicting status")
            status = "open"

        elif normalized.endswith(" are closed"):
            if status not in {None, "closed"}:
                raise SQLExecutionUnavailable("Conflicting status")
            status = "closed"

        elif normalized.endswith(" are critical"):
            if severity not in {None, "critical"}:
                raise SQLExecutionUnavailable("Conflicting severity")
            severity = "critical"

        if overdue:
            if status == "closed":
                raise SQLExecutionUnavailable("Conflicting overdue status")
            status = "open"

        return FindingQuery(
            operation="count" if operation in {"count", "how many"} else "list",
            status=status,
            severity=severity,
            overdue=bool(overdue),
            audit_code=audit_code,
        )


class SQLRetrievalExecutor:
    def execute(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        query: str,
        plan: QueryPlan,
        access_scope: RetrievalAccessScope,
    ) -> PlannedRetrievalExecution:

        if access_scope.tenant_id != tenant_id:
            raise PermissionError("SQL tenant mismatch")

        if not access_scope.policies_resolved or access_scope.allowed_document_ids is None:
            raise PermissionError("SQL requires resolved document scope")

        if plan.strategies != (RetrievalStrategy.SQL,):
            raise SQLExecutionUnavailable("Unsupported SQL execution plan")

        if not 1 <= plan.top_k <= MAX_SQL_ROWS:
            raise ValueError("Invalid SQL row budget")

        snapshot = access_scope.snapshot

        if (
            snapshot.as_of is not None
            or snapshot.period_start is not None
            or snapshot.version_numbers
        ):
            raise SQLExecutionUnavailable("Historical structured queries are unsupported")

        request = FindingQueryInterpreter.interpret(query)

        if not access_scope.allowed_document_ids:
            return self._result(plan, [])

        statement = (
            select(
                AuditFinding.finding_code,
                AuditFinding.audit_code,
                AuditFinding.title,
                AuditFinding.severity,
                AuditFinding.status,
                AuditFinding.owner,
                AuditFinding.due_date,
                Chunk.id.label("chunk_id"),
                Chunk.content,
                Chunk.page_number,
                Document.id.label("document_id"),
                Document.title.label("document_title"),
                DocumentVersion.id.label("version_id"),
                DocumentVersion.version_number,
                func.count().over().label("matching_count"),
            )
            .select_from(AuditFinding)
            .join(Chunk, AuditFinding.evidence_chunk_id == Chunk.id)
            .join(
                DocumentVersion,
                Chunk.document_version_id == DocumentVersion.id,
            )
            .join(
                Document,
                DocumentVersion.document_id == Document.id,
            )
            .where(
                AuditFinding.tenant_id == tenant_id,
                *build_access_predicates(access_scope),
                *build_version_predicates(access_scope),
            )
        )

        if request.audit_code:
            statement = statement.where(AuditFinding.audit_code == request.audit_code)

        if request.status:
            statement = statement.where(AuditFinding.status == request.status)

        if request.severity:
            statement = statement.where(AuditFinding.severity == request.severity)

        if request.overdue:
            statement = statement.where(AuditFinding.due_date < func.current_date())

        statement = statement.order_by(
            AuditFinding.severity,
            AuditFinding.finding_code,
            AuditFinding.id,
        ).limit(plan.top_k)

        bind = session.get_bind()

        if not isinstance(bind, Engine):
            raise SQLExecutionUnavailable("SQL requires an independent database connection")

        if bind.dialect.name != "postgresql":
            raise SQLExecutionUnavailable("SQL requires PostgreSQL")

        try:
            with bind.connect() as connection:
                with connection.begin():
                    connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                    connection.exec_driver_sql("SET LOCAL statement_timeout = '2000ms'")
                    rows = connection.execute(statement).mappings().all()

        except DBAPIError:
            raise SQLExecutionUnavailable("Structured database execution failed") from None

        if not rows:
            return self._result(plan, [])

        matching_count = int(rows[0]["matching_count"])

        if matching_count != len(rows):
            raise SQLExecutionUnavailable("Structured result exceeds evidence budget")

        codes = {row["finding_code"] for row in rows}

        if len(codes) != matching_count:
            raise SQLExecutionUnavailable("Ambiguous finding identities")

        results: list[RetrievalResult] = []

        for row in rows:
            expected_source = (
                f"Finding {row['finding_code']}; "
                f"audit {row['audit_code']}; "
                f"title {row['title']}; "
                f"severity {row['severity']}; "
                f"status {row['status']}; "
                f"owner {row['owner']}; "
                f"due {row['due_date'].isoformat()}."
            )

            if row["content"].strip() != expected_source:
                raise SQLExecutionUnavailable("Structured record conflicts with source")

            content = (
                f"{expected_source}\n"
                "Authorized SQL result metadata: "
                f"operation={request.operation}; "
                f"audit_filter={request.audit_code or 'all'}; "
                f"status_filter={request.status or 'all'}; "
                f"severity_filter={request.severity or 'all'}; "
                f"overdue_filter={request.overdue}; "
                f"complete_matching_count={matching_count}."
            )

            results.append(
                RetrievalResult(
                    chunk_id=row["chunk_id"],
                    document_id=row["document_id"],
                    document_title=row["document_title"],
                    document_version_id=row["version_id"],
                    version_number=row["version_number"],
                    page_number=row["page_number"],
                    content=content,
                    similarity=0.0,
                    retrieval_method="sql",
                )
            )

        return self._result(plan, results)

    @staticmethod
    def _result(
        plan: QueryPlan,
        results: list[RetrievalResult],
    ) -> PlannedRetrievalExecution:
        return PlannedRetrievalExecution(
            results=results,
            requested_path=plan.path,
            executed_path=QueryPath.NORMAL,
            requested_strategies=plan.strategies,
        )
