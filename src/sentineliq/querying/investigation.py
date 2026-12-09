import logging
from dataclasses import dataclass
from time import perf_counter
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy.orm import Session

from sentineliq.api.v1.schemas import CitationResponse
from sentineliq.contracts import AuthorizationContext
from sentineliq.rag.service import RAGService

logger = logging.getLogger(__name__)

SUPPORTED_AUDIT = "AUD-2026-014"
MAX_STEPS = 4
MAX_WORKFLOW_SECONDS = 60.0

Strategy = Literal["hybrid", "temporal", "graph", "sql"]


class InvestigationRequest(BaseModel):
    audit_code: Literal["AUD-2026-014"]


class InvestigationSection(BaseModel):
    step_id: str
    title: str
    strategy: Strategy

    status: Literal[
        "supported",
        "withheld",
        "failed",
        "skipped",
    ]

    answer: str | None = None
    citations: list[CitationResponse]

    trust_state: str | None = None
    verification_confidence: float | None = None

    latency_ms: float = 0.0
    routing_api_calls: int = 0
    verification_api_calls: int = 0
    correction_attempts: int = 0

    reason: str | None = None


class InvestigationResponse(BaseModel):
    investigation_id: str
    audit_code: str

    status: Literal[
        "complete",
        "partial",
        "insufficient_evidence",
    ]

    requires_review: bool

    steps: list[InvestigationSection]

    planned_steps: int
    attempted_steps: int
    supported_steps: int

    latency_ms: float
    routing_api_calls: int
    verification_api_calls: int
    correction_attempts: int


@dataclass(frozen=True, slots=True)
class InvestigationStep:
    step_id: str
    title: str
    strategy: Strategy
    question: str
    limit: int


class InvestigationPlanner:
    @staticmethod
    def plan(
        audit_code: str,
    ) -> tuple[InvestigationStep, ...]:

        if audit_code != SUPPORTED_AUDIT:
            raise ValueError("Unsupported audit workflow")

        return (
            InvestigationStep(
                step_id="I01",
                title="Current access control policy",
                strategy="hybrid",
                question=("What is the current Payment Gateway Access Control Policy?"),
                limit=5,
            ),
            InvestigationStep(
                step_id="I02",
                title="Historical access control policy",
                strategy="temporal",
                question=("What was the Payment Gateway Access Control Policy in 2025?"),
                limit=5,
            ),
            InvestigationStep(
                step_id="I03",
                title="Audited system and responsible team",
                strategy="graph",
                question=("Which team owns the system audited by AUD-2026-014?"),
                limit=5,
            ),
            InvestigationStep(
                step_id="I04",
                title="Open audit findings",
                strategy="sql",
                question=("List open findings for audit AUD-2026-014"),
                limit=20,
            ),
        )


class InvestigationEngine:
    def __init__(
        self,
        rag_service: RAGService,
    ) -> None:
        self._rag_service = rag_service

    def run(
        self,
        *,
        session: Session,
        authorization: AuthorizationContext,
        audit_code: str,
    ) -> InvestigationResponse:

        if not authorization.has_permission("knowledge:query"):
            raise PermissionError("Investigation permission required")

        plan = InvestigationPlanner.plan(audit_code)

        if len(plan) > MAX_STEPS:
            raise ValueError("Investigation step budget exceeded")

        started = perf_counter()

        sections: list[InvestigationSection] = []

        attempted = 0
        stopped = False

        for step in plan:
            if stopped or perf_counter() - started >= MAX_WORKFLOW_SECONDS:
                sections.append(
                    InvestigationSection(
                        step_id=step.step_id,
                        title=step.title,
                        strategy=step.strategy,
                        status="skipped",
                        citations=[],
                        reason="execution_budget_or_failure",
                    )
                )
                continue

            step_started = perf_counter()
            attempted += 1

            try:
                result = self._rag_service.answer(
                    session=session,
                    tenant_id=authorization.tenant_id,
                    authorization=authorization,
                    question=step.question,
                    limit=step.limit,
                )

            except Exception as exc:
                session.rollback()

                logger.warning(
                    "investigation_step_failed",
                    extra={
                        "step_id": step.step_id,
                        "error_type": type(exc).__name__,
                    },
                )

                sections.append(
                    InvestigationSection(
                        step_id=step.step_id,
                        title=step.title,
                        strategy=step.strategy,
                        status="failed",
                        citations=[],
                        latency_ms=(perf_counter() - step_started) * 1000,
                        reason="step_execution_failed",
                    )
                )

                stopped = True
                continue

            if step.strategy == "hybrid":
                route_matches = not any(
                    strategy in result.techniques for strategy in ("temporal", "graph", "sql")
                )
            else:
                route_matches = step.strategy in result.techniques

            supported = (
                result.trust_state == "supported"
                and not result.degraded
                and not result.requires_review
                and route_matches
                and result.verification_confidence is not None
                and result.verification_confidence >= 0.8
                and bool(result.citations)
            )

            citations = []

            if supported:
                citations = [
                    CitationResponse(
                        number=citation.number,
                        document_id=citation.document_id,
                        document_title=citation.document_title,
                        document_version_id=(citation.document_version_id),
                        version_number=citation.version_number,
                        page_number=citation.page_number,
                        chunk_id=citation.chunk_id,
                        excerpt=citation.excerpt,
                    )
                    for citation in result.citations
                ]

            sections.append(
                InvestigationSection(
                    step_id=step.step_id,
                    title=step.title,
                    strategy=step.strategy,
                    status="supported" if supported else "withheld",
                    answer=result.answer if supported else None,
                    citations=citations,
                    trust_state=result.trust_state,
                    verification_confidence=(result.verification_confidence),
                    latency_ms=(perf_counter() - step_started) * 1000,
                    routing_api_calls=result.routing_api_calls,
                    verification_api_calls=(result.verification_api_calls),
                    correction_attempts=(result.correction_attempts),
                    reason=(
                        None
                        if supported
                        else (
                            "strategy_mismatch" if not route_matches else "evidence_not_releasable"
                        )
                    ),
                )
            )

        supported_count = sum(section.status == "supported" for section in sections)

        status: Literal[
            "complete",
            "partial",
            "insufficient_evidence",
        ]

        if supported_count == len(plan):
            status = "complete"
        elif supported_count:
            status = "partial"
        else:
            status = "insufficient_evidence"

        return InvestigationResponse(
            investigation_id=str(uuid4()),
            audit_code=audit_code,
            status=status,
            requires_review=status != "complete",
            steps=sections,
            planned_steps=len(plan),
            attempted_steps=attempted,
            supported_steps=supported_count,
            latency_ms=(perf_counter() - started) * 1000,
            routing_api_calls=sum(section.routing_api_calls for section in sections),
            verification_api_calls=sum(section.verification_api_calls for section in sections),
            correction_attempts=sum(section.correction_attempts for section in sections),
        )
