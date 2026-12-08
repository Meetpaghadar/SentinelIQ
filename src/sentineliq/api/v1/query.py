from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from sentineliq.api.v1.schemas import (
    CitationResponse,
    QueryRequest,
    QueryResponse,
)
from sentineliq.auth.dependencies import AuthenticatedUser
from sentineliq.auth.permissions import require_permission
from sentineliq.config import get_settings
from sentineliq.db.session import get_db
from sentineliq.decision import JevDecisionProvider
from sentineliq.embeddings.service import EmbeddingService
from sentineliq.evidence.verifier import EvidenceVerifier
from sentineliq.querying import QueryPlanner
from sentineliq.querying.memory import (
    ConversationMemory,
    FollowupUnresolved,
    MemoryConflict,
    MemoryUnavailable,
)
from sentineliq.rag.service import RAGService
from sentineliq.retrieval.service import RetrievalService

router = APIRouter(
    prefix="/api/v1",
    tags=["query"],
)


def _build_query_planner() -> QueryPlanner:
    settings = get_settings()

    if not settings.jev_enabled:
        return QueryPlanner()

    api_key = (settings.jev_api_key or "").strip()

    if not api_key:
        raise RuntimeError("Jev routing is enabled but the API key is missing")

    return QueryPlanner(
        decision_provider=JevDecisionProvider(
            api_key=api_key,
            model=settings.jev_model,
            timeout_seconds=settings.jev_timeout_seconds,
        ),
        min_route_confidence=(settings.jev_min_route_confidence),
    )


def _build_evidence_verifier() -> EvidenceVerifier | None:
    settings = get_settings()

    if not settings.jev_enabled:
        return None

    api_key = (settings.jev_api_key or "").strip()

    if not api_key:
        raise RuntimeError("Jev verification is enabled but the API key is missing")

    return EvidenceVerifier(
        decision_provider=JevDecisionProvider(
            api_key=api_key,
            model=settings.jev_model,
            timeout_seconds=settings.jev_timeout_seconds,
        ),
    )


@router.post(
    "/query",
    response_model=QueryResponse,
)
def query_knowledge(
    request: QueryRequest,
    current_user: AuthenticatedUser = Depends(require_permission("knowledge:query")),
    session: Session = Depends(get_db),
) -> QueryResponse:
    authorization = current_user.authorization_context()

    memory_enabled = request.remember or request.conversation_id is not None

    memory = None
    question = request.question
    conversation_id = None

    if memory_enabled:
        try:
            memory = ConversationMemory.prepare(
                session=session,
                authorization=authorization,
                question=request.question,
                conversation_id=request.conversation_id,
            )

        except MemoryUnavailable:
            raise HTTPException(
                status_code=404,
                detail="Conversation unavailable",
            ) from None

        except FollowupUnresolved:
            raise HTTPException(
                status_code=422,
                detail="Please restate the question with its full context",
            ) from None

        question = memory.resolved_query

    embedding_service = EmbeddingService()

    retrieval_service = RetrievalService(embedding_service)

    rag_service = RAGService(
        retrieval_service,
        query_planner=_build_query_planner(),
        evidence_verifier=_build_evidence_verifier(),
    )

    result = rag_service.answer(
        session=session,
        tenant_id=authorization.tenant_id,
        question=question,
        limit=request.limit,
        authorization=authorization,
    )

    if memory is not None:
        try:
            conversation_id = ConversationMemory.save(
                session=session,
                authorization=authorization,
                context=memory,
                supported=(result.trust_state == "supported" and not result.degraded),
            )

        except MemoryConflict:
            raise HTTPException(
                status_code=409,
                detail="Conversation changed; please retry",
            ) from None

    return QueryResponse(
        conversation_id=conversation_id,
        context_used=memory.context_used if memory else False,
        answer=result.answer,
        citations=[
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
        ],
        # Execution metadata.
        degraded=result.degraded,
        degradation_reason=result.degradation_reason,
        selected_path=result.selected_path,
        executed_path=result.executed_path,
        # Adaptive routing telemetry.
        routing_source=result.routing_source,
        routing_choice=result.routing_choice,
        routing_confidence=result.routing_confidence,
        routing_fallback_reason=(result.routing_fallback_reason),
        routing_model=result.routing_model,
        routing_input_tokens=result.routing_input_tokens,
        routing_output_tokens=result.routing_output_tokens,
        routing_latency_ms=result.routing_latency_ms,
        routing_api_calls=result.routing_api_calls,
        # Evidence verification and trust.
        trust_state=result.trust_state,
        requires_review=result.requires_review,
        verification_reason=(result.verification_reason),
        verification_confidence=(result.verification_confidence),
        verification_api_calls=(result.verification_api_calls),
        verification_latency_ms=(result.verification_latency_ms),
        # Corrective retrieval telemetry.
        correction_attempts=result.correction_attempts,
        correction_recovered=result.correction_recovered,
        correction_reason=result.correction_reason,
    )


@router.delete(
    "/conversations/{conversation_id}",
    status_code=204,
    response_class=Response,
)
def delete_conversation(
    conversation_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("knowledge:query")),
    session: Session = Depends(get_db),
) -> Response:

    removed = ConversationMemory.remove(
        session=session,
        authorization=current_user.authorization_context(),
        conversation_id=conversation_id,
    )

    if not removed:
        raise HTTPException(
            status_code=404,
            detail="Conversation unavailable",
        )

    return Response(status_code=204)
