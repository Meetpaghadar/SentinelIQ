import re
from dataclasses import dataclass, replace
from time import perf_counter
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from sentineliq.contracts import (
    AuthorizationContext,
    GenerationRequest,
    LLMProvider,
    QueryVariantOrigin,
)
from sentineliq.contracts.query import QueryIntent, QueryPath, QueryPlan
from sentineliq.providers import (
    OpenAIGenerationProvider,
)
from sentineliq.querying import (
    HypotheticalQuery,
    QueryAnalyzer,
    QueryExpander,
    QueryPlanExecutor,
    QueryPlanner,
    QueryRewriter,
    RetrievalBackend,
)
from sentineliq.rag.context import (
    ContextAssembler,
)
from sentineliq.retrieval.access import (
    RetrievalAccessScope,
    resolve_access_scope,
)

INSUFFICIENT_EVIDENCE_ANSWER = (
    "The available sources do not provide enough information to answer this question."
)


def is_insufficient_evidence_answer(answer: str) -> bool:
    normalized = " ".join(answer.split()).casefold()
    expected = " ".join(INSUFFICIENT_EVIDENCE_ANSWER.split()).casefold()

    if normalized == expected:
        return True

    refusal_markers = (
        "do not provide enough information",
        "does not provide enough information",
        "not enough information to answer",
        "insufficient information to answer",
        "insufficient evidence",
        "cannot answer based on the available sources",
        "cannot answer from the available sources",
        "sources do not contain enough information",
        "sources don't contain enough information",
        "excerpts do not contain enough information",
        "excerpts don't contain enough information",
        "evidence does not contain enough information",
    )

    return any(marker in normalized for marker in refusal_markers)


@dataclass(frozen=True)
class Citation:
    number: int
    document_id: UUID
    document_title: str
    document_version_id: UUID
    version_number: int
    page_number: int | None
    chunk_id: UUID
    excerpt: str


@dataclass(frozen=True)
class RAGAnswer:
    answer: str
    citations: list[Citation]
    retrieval_query: str

    rewrite_used: bool = False
    retrieved_titles: tuple[str, ...] = ()
    techniques: tuple[str, ...] = ()

    degraded: bool = False
    degradation_reason: str | None = None

    selected_path: str | None = None
    executed_path: str | None = None

    routing_source: str = "deterministic"
    routing_choice: str | None = None
    routing_confidence: float | None = None
    routing_fallback_reason: str | None = None

    routing_model: str | None = None
    routing_input_tokens: int | None = None
    routing_output_tokens: int | None = None
    routing_latency_ms: float | None = None
    routing_api_calls: int = 0

    dense_latency_ms: float | None = None
    sparse_latency_ms: float | None = None
    fusion_latency_ms: float | None = None
    rerank_latency_ms: float | None = None
    parent_expansion_latency_ms: float | None = None

    dense_candidate_count: int | None = None
    sparse_candidate_count: int | None = None
    fused_candidate_count: int | None = None
    rerank_candidate_count: int | None = None
    final_result_count: int | None = None

    rerank_fallback_used: bool = False

    generation_provider: str | None = None
    generation_model: str | None = None

    input_tokens: int | None = None
    output_tokens: int | None = None

    generation_latency_ms: float | None = None
    total_rag_latency_ms: float | None = None


class RAGService:
    def __init__(
        self,
        retrieval_service: RetrievalBackend,
        generation_provider: LLMProvider | None = None,
        context_assembler: ContextAssembler | None = None,
        query_planner: QueryPlanner | None = None,
        query_rewriter: QueryRewriter | None = None,
        query_expander: QueryExpander | None = None,
        hyde_generator: HypotheticalQuery | None = None,
    ) -> None:
        self._generation_provider = generation_provider or OpenAIGenerationProvider()

        self._context_assembler = context_assembler or ContextAssembler()

        self._query_analyzer = QueryAnalyzer()

        self._query_planner = query_planner or QueryPlanner()

        self._query_rewriter = query_rewriter or QueryRewriter(self._generation_provider)

        self._query_expander = query_expander or QueryExpander(self._generation_provider)

        self._hyde_generator = hyde_generator or HypotheticalQuery(self._generation_provider)

        self._query_executor = QueryPlanExecutor(retrieval_service)

    def answer(
        self,
        session: Session,
        tenant_id: UUID,
        question: str,
        authorization: AuthorizationContext,
        limit: int = 5,
    ) -> RAGAnswer:
        rag_started = perf_counter()

        question = question.strip()

        if not question:
            raise ValueError("Question cannot be empty")

        if authorization.tenant_id != tenant_id:
            raise ValueError("Authorization tenant does not match requested tenant")

        if not authorization.has_permission("knowledge:query"):
            raise PermissionError("knowledge:query permission is required")

        if limit <= 0 or limit > 20:
            raise ValueError("limit must be between 1 and 20")

        analysis = self._query_analyzer.analyze(question)

        plan = self._query_planner.plan(analysis)

        # Pure conversational queries bypass retrieval and generation.
        # Authorization checks must remain before this branch.
        if analysis.intent is QueryIntent.CONVERSATIONAL and plan.path is QueryPath.FAST:
            return RAGAnswer(
                answer=self._conversational_response(question),
                citations=[],
                retrieval_query=question,
                selected_path=plan.path.value,
                executed_path=QueryPath.FAST.value,
                routing_source=plan.routing_source,
                routing_choice=plan.routing_choice,
                routing_confidence=plan.routing_confidence,
                routing_fallback_reason=plan.routing_fallback_reason,
                routing_model=plan.routing_model,
                routing_input_tokens=plan.routing_input_tokens,
                routing_output_tokens=plan.routing_output_tokens,
                routing_latency_ms=plan.routing_latency_ms,
                routing_api_calls=plan.routing_api_calls,
                final_result_count=0,
                total_rag_latency_ms=self._elapsed_ms(rag_started),
            )

        plan = replace(
            plan,
            top_k=limit,
            candidate_k=max(
                plan.candidate_k,
                limit * 2,
            ),
        )

        access_scope = self._access_scope(
            session=session,
            tenant_id=tenant_id,
            authorization=authorization,
        )

        retrieval_query = question
        rewrite_used = False
        techniques: list[str] = []
        variant_queries: tuple[str, ...] = ()
        executor_query = question

        # Query rewriting.
        if plan.rewrite:
            variant = self._query_rewriter.rewrite(question)

            retrieval_query = variant.text
            executor_query = variant.text

            rewrite_used = variant.origin is QueryVariantOrigin.REWRITE

            if rewrite_used:
                techniques.append("rewrite")

        # Hypothetical document embeddings.
        if plan.hyde:
            hypothetical = self._hyde_generator.generate(question)

            if hypothetical is not None:
                retrieval_query = hypothetical.text

                variant_queries = (hypothetical.text,)

                executor_query = question

                techniques.append("hyde")

        # Multi-query retrieval and optional RAG-Fusion.
        elif plan.multi_query:
            alternates = self._query_expander.expand(question)

            if alternates:
                retrieval_query = question

                variant_queries = (
                    question,
                    *[item.text for item in alternates],
                )

                executor_query = question

                techniques.append("multi_query")

                if plan.rag_fusion:
                    techniques.append("rag_fusion")

        if plan.rerank:
            techniques.append("rerank")

        if plan.parent_expansion:
            techniques.append("parent_expansion")

        # Execute the selected retrieval plan.
        execution = self._query_executor.execute(
            session=session,
            tenant_id=tenant_id,
            query=executor_query,
            plan=plan,
            access_scope=access_scope,
            variant_queries=variant_queries,
        )

        retrieval_metrics = self._retrieval_metrics()

        results = execution.results

        retrieved_titles = tuple(result.document_title for result in results)

        # No retrieved evidence.
        if not results:
            return self._build_non_generated_answer(
                answer=INSUFFICIENT_EVIDENCE_ANSWER,
                retrieval_query=retrieval_query,
                rewrite_used=rewrite_used,
                retrieved_titles=retrieved_titles,
                techniques=techniques,
                plan=plan,
                execution=execution,
                retrieval_metrics=retrieval_metrics,
                rag_started=rag_started,
            )

        # Assemble authorized evidence.
        assembled = self._context_assembler.assemble(results)

        if not assembled.items:
            return self._build_non_generated_answer(
                answer=INSUFFICIENT_EVIDENCE_ANSWER,
                retrieval_query=retrieval_query,
                rewrite_used=rewrite_used,
                retrieved_titles=retrieved_titles,
                techniques=techniques,
                plan=plan,
                execution=execution,
                retrieval_metrics=retrieval_metrics,
                rag_started=rag_started,
            )

        # Grounded answer generation.
        generation = self._generation_provider.generate(
            GenerationRequest(
                instructions=(
                    "You are SentinelIQ, a grounded "
                    "enterprise knowledge assistant. "
                    "Answer using only the supplied "
                    "authorized evidence. "
                    "Do not use outside knowledge. "
                    "Every factual claim must be "
                    "supported by the supplied evidence. "
                    "Cite supporting evidence using "
                    "[1], [2], and so on. "
                    "If the supplied evidence does not "
                    "contain enough information to answer "
                    "the question, respond with exactly: "
                    f"{INSUFFICIENT_EVIDENCE_ANSWER} "
                    "When returning that response, do not "
                    "include citations, explanation, "
                    "additional text, or source numbers. "
                    "Do not invent or infer unsupported "
                    "facts."
                ),
                input_text=(f"Question:\n{question}\n\nAuthorized evidence:\n{assembled.text}"),
            )
        )

        answer = generation.text.strip()

        # Generated insufficient-evidence response.
        if is_insufficient_evidence_answer(answer):
            return RAGAnswer(
                answer=INSUFFICIENT_EVIDENCE_ANSWER,
                citations=[],
                retrieval_query=retrieval_query,
                rewrite_used=rewrite_used,
                retrieved_titles=retrieved_titles,
                techniques=tuple(techniques),
                degraded=execution.degraded,
                degradation_reason=(execution.degradation_reason),
                selected_path=plan.path.value,
                executed_path=execution.executed_path.value,
                routing_source=plan.routing_source,
                routing_choice=plan.routing_choice,
                routing_confidence=plan.routing_confidence,
                routing_fallback_reason=plan.routing_fallback_reason,
                routing_model=plan.routing_model,
                routing_input_tokens=plan.routing_input_tokens,
                routing_output_tokens=plan.routing_output_tokens,
                routing_latency_ms=plan.routing_latency_ms,
                routing_api_calls=plan.routing_api_calls,
                **self._retrieval_metric_fields(retrieval_metrics),
                generation_provider=generation.provider,
                generation_model=generation.model,
                input_tokens=generation.input_tokens,
                output_tokens=generation.output_tokens,
                generation_latency_ms=generation.latency_ms,
                total_rag_latency_ms=self._elapsed_ms(rag_started),
            )

        # Identify citation references used in the answer.
        used_numbers = self._used_citation_numbers(
            answer,
            len(assembled.items),
        )

        citations: list[Citation] = []

        for item in assembled.items:
            if item.number not in used_numbers:
                continue

            result = item.result

            citations.append(
                Citation(
                    number=item.number,
                    document_id=result.document_id,
                    document_title=result.document_title,
                    document_version_id=(result.document_version_id),
                    version_number=result.version_number,
                    page_number=result.page_number,
                    chunk_id=result.chunk_id,
                    excerpt=self._build_excerpt(result.content),
                )
            )

        # Successful grounded response.
        return RAGAnswer(
            answer=answer,
            citations=citations,
            retrieval_query=retrieval_query,
            rewrite_used=rewrite_used,
            retrieved_titles=retrieved_titles,
            techniques=tuple(techniques),
            degraded=execution.degraded,
            degradation_reason=execution.degradation_reason,
            selected_path=plan.path.value,
            executed_path=execution.executed_path.value,
            routing_source=plan.routing_source,
            routing_choice=plan.routing_choice,
            routing_confidence=plan.routing_confidence,
            routing_fallback_reason=plan.routing_fallback_reason,
            routing_model=plan.routing_model,
            routing_input_tokens=plan.routing_input_tokens,
            routing_output_tokens=plan.routing_output_tokens,
            routing_latency_ms=plan.routing_latency_ms,
            routing_api_calls=plan.routing_api_calls,
            **self._retrieval_metric_fields(retrieval_metrics),
            generation_provider=generation.provider,
            generation_model=generation.model,
            input_tokens=generation.input_tokens,
            output_tokens=generation.output_tokens,
            generation_latency_ms=generation.latency_ms,
            total_rag_latency_ms=self._elapsed_ms(rag_started),
        )

    @staticmethod
    def _conversational_response(
        question: str,
    ) -> str:
        normalized = " ".join(question.casefold().split()).strip(" !?.,")

        if normalized.startswith(("thanks", "thank you")):
            return "You're welcome! Let me know if you need anything else."

        if normalized in {
            "bye",
            "goodbye",
            "good night",
        }:
            return "Goodbye! Feel free to return whenever you need assistance."

        if normalized == "how are you":
            return "I'm ready to help you explore your organization's knowledge and documents."

        return (
            "Hello! I'm SentinelIQ, your enterprise knowledge assistant. How can I help you today?"
        )

    def _retrieval_metrics(
        self,
    ) -> Any | None:
        retrieval_service = getattr(
            self._query_executor,
            "_retrieval_service",
            None,
        )

        if retrieval_service is None:
            return None

        metrics_method = getattr(
            retrieval_service,
            "metrics",
            None,
        )

        if not callable(metrics_method):
            return None

        return metrics_method()

    @staticmethod
    def _retrieval_metric_fields(
        retrieval_metrics: Any | None,
    ) -> dict[str, Any]:
        if retrieval_metrics is None:
            return {
                "dense_latency_ms": None,
                "sparse_latency_ms": None,
                "fusion_latency_ms": None,
                "rerank_latency_ms": None,
                "parent_expansion_latency_ms": None,
                "dense_candidate_count": None,
                "sparse_candidate_count": None,
                "fused_candidate_count": None,
                "rerank_candidate_count": None,
                "final_result_count": None,
                "rerank_fallback_used": False,
            }

        return {
            "dense_latency_ms": getattr(
                retrieval_metrics,
                "dense_latency_ms",
                None,
            ),
            "sparse_latency_ms": getattr(
                retrieval_metrics,
                "sparse_latency_ms",
                None,
            ),
            "fusion_latency_ms": getattr(
                retrieval_metrics,
                "fusion_latency_ms",
                None,
            ),
            "rerank_latency_ms": getattr(
                retrieval_metrics,
                "rerank_latency_ms",
                None,
            ),
            "parent_expansion_latency_ms": getattr(
                retrieval_metrics,
                "parent_expansion_latency_ms",
                None,
            ),
            "dense_candidate_count": getattr(
                retrieval_metrics,
                "dense_candidate_count",
                None,
            ),
            "sparse_candidate_count": getattr(
                retrieval_metrics,
                "sparse_candidate_count",
                None,
            ),
            "fused_candidate_count": getattr(
                retrieval_metrics,
                "fused_candidate_count",
                None,
            ),
            "rerank_candidate_count": getattr(
                retrieval_metrics,
                "rerank_candidate_count",
                None,
            ),
            "final_result_count": getattr(
                retrieval_metrics,
                "final_result_count",
                None,
            ),
            "rerank_fallback_used": getattr(
                retrieval_metrics,
                "rerank_fallback_used",
                False,
            ),
        }

    @classmethod
    def _build_non_generated_answer(
        cls,
        *,
        answer: str,
        retrieval_query: str,
        rewrite_used: bool,
        retrieved_titles: tuple[str, ...],
        techniques: list[str],
        plan: QueryPlan,
        execution: Any,
        retrieval_metrics: Any | None,
        rag_started: float,
    ) -> RAGAnswer:
        return RAGAnswer(
            answer=answer,
            citations=[],
            retrieval_query=retrieval_query,
            rewrite_used=rewrite_used,
            retrieved_titles=retrieved_titles,
            techniques=tuple(techniques),
            degraded=execution.degraded,
            degradation_reason=execution.degradation_reason,
            selected_path=plan.path.value,
            executed_path=execution.executed_path.value,
            routing_source=plan.routing_source,
            routing_choice=plan.routing_choice,
            routing_confidence=plan.routing_confidence,
            routing_fallback_reason=plan.routing_fallback_reason,
            routing_model=plan.routing_model,
            routing_input_tokens=plan.routing_input_tokens,
            routing_output_tokens=plan.routing_output_tokens,
            routing_latency_ms=plan.routing_latency_ms,
            routing_api_calls=plan.routing_api_calls,
            **cls._retrieval_metric_fields(retrieval_metrics),
            total_rag_latency_ms=cls._elapsed_ms(rag_started),
        )

    @staticmethod
    def _elapsed_ms(
        started: float,
    ) -> float:
        return (perf_counter() - started) * 1000.0

    @staticmethod
    def _access_scope(
        *,
        session: Session,
        tenant_id: UUID,
        authorization: AuthorizationContext,
    ) -> RetrievalAccessScope:
        if authorization.tenant_id != tenant_id:
            raise ValueError("Authorization tenant does not match requested tenant")

        return resolve_access_scope(
            session,
            authorization,
        )

    @staticmethod
    def _used_citation_numbers(
        answer: str,
        maximum: int,
    ) -> set[int]:
        numbers = {
            int(match)
            for match in re.findall(
                r"\[(\d+)\]",
                answer,
            )
        }

        return {number for number in numbers if 1 <= number <= maximum}

    @staticmethod
    def _build_excerpt(
        content: str,
        maximum_length: int = 300,
    ) -> str:
        cleaned = " ".join(content.split())

        if len(cleaned) <= maximum_length:
            return cleaned

        return cleaned[:maximum_length].rstrip() + "..."
