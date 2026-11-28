import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from uuid import UUID

from sentineliq.auth.dependencies import resolve_authenticated_user
from sentineliq.contracts import GenerationRequest, GenerationResult, LLMProvider
from sentineliq.db.session import SessionLocal
from sentineliq.decision import JevDecisionProvider
from sentineliq.embeddings.service import EmbeddingService
from sentineliq.evaluation.cases import FROZEN_CASES, HARDER_CASES
from sentineliq.evaluation.retrieval_metrics import (
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
)
from sentineliq.providers import OpenAIGenerationProvider
from sentineliq.querying import QueryAnalyzer, QueryPlanner
from sentineliq.rag.service import RAGService, is_insufficient_evidence_answer
from sentineliq.retrieval.service import RetrievalService


class CountingLLMProvider:
    def __init__(self, inner: LLMProvider) -> None:
        self._inner = inner
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.total_latency_ms = 0.0

    def generate(self, request: GenerationRequest) -> GenerationResult:
        self.calls += 1
        started = perf_counter()

        result = self._inner.generate(request)

        self.total_latency_ms += (perf_counter() - started) * 1000.0
        self.input_tokens += result.input_tokens or 0
        self.output_tokens += result.output_tokens or 0

        return result


def _planner_for_mode(mode: str) -> QueryPlanner:
    jev_key = os.environ.get("SENTINELIQ_JEV_API_KEY")
    decision_provider = None

    if mode == "jev" and jev_key:
        decision_provider = JevDecisionProvider(api_key=jev_key)

    return QueryPlanner(
        enable_rewrite=mode == "rewrite",
        enable_multi_query=mode in {"multi", "fusion"},
        enable_rag_fusion=mode == "fusion",
        enable_hyde=mode == "hyde",
        decision_provider=decision_provider,
    )


def _average(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def main() -> None:
    stdout = sys.stdout
    reconfigure = getattr(stdout, "reconfigure", None)

    if callable(reconfigure):
        reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant-id", required=True, type=UUID)
    parser.add_argument("--user-id", required=True, type=UUID)
    parser.add_argument(
        "--set",
        choices=("frozen", "harder"),
        default="frozen",
    )
    parser.add_argument(
        "--mode",
        choices=("baseline", "rewrite", "multi", "fusion", "hyde", "jev"),
        default="baseline",
    )
    parser.add_argument("--output-json", type=Path, default=None)

    args = parser.parse_args()

    cases = FROZEN_CASES if args.set == "frozen" else HARDER_CASES

    planner = _planner_for_mode(args.mode)

    embedding_service = EmbeddingService()
    retrieval_service = RetrievalService(embedding_service)

    generation_provider = CountingLLMProvider(OpenAIGenerationProvider())

    rag_service = RAGService(
        retrieval_service,
        generation_provider=generation_provider,
        query_planner=planner,
    )

    analyzer = QueryAnalyzer()

    passed = 0
    routing_correct = 0

    recall_scores: list[float] = []
    rr_scores: list[float] = []
    ndcg_scores: list[float] = []

    total_rag_latencies: list[float] = []
    dense_latencies: list[float] = []
    sparse_latencies: list[float] = []
    fusion_latencies: list[float] = []
    rerank_latencies: list[float] = []
    parent_latencies: list[float] = []
    generation_latencies: list[float] = []

    reranker_calls = 0
    reranker_fallbacks = 0

    per_case_results: list[dict[str, object]] = []

    # Day 2: category-level benchmark diagnostics.
    category_results: dict[str, dict[str, int]] = {}

    with SessionLocal() as session:
        authenticated_user = resolve_authenticated_user(
            session,
            user_id=args.user_id,
            tenant_id=args.tenant_id,
        )

        if "knowledge:query" not in authenticated_user.permissions:
            raise PermissionError("knowledge:query permission is required")

        authorization = authenticated_user.authorization_context()

        for index, case in enumerate(cases, start=1):
            analysis = analyzer.analyze(case.question)
            plan = planner.plan(analysis)

            if plan.path.value == case.expected_path:
                routing_correct += 1

            started = perf_counter()

            result = rag_service.answer(
                session=session,
                tenant_id=args.tenant_id,
                question=case.question,
                authorization=authorization,
            )

            measured_latency_ms = (perf_counter() - started) * 1000.0

            total_latency = (
                result.total_rag_latency_ms
                if result.total_rag_latency_ms is not None
                else measured_latency_ms
            )

            total_rag_latencies.append(total_latency)

            if result.dense_latency_ms is not None:
                dense_latencies.append(result.dense_latency_ms)

            if result.sparse_latency_ms is not None:
                sparse_latencies.append(result.sparse_latency_ms)

            if result.fusion_latency_ms is not None:
                fusion_latencies.append(result.fusion_latency_ms)

            if result.rerank_latency_ms is not None:
                rerank_latencies.append(result.rerank_latency_ms)

            if result.parent_expansion_latency_ms is not None:
                parent_latencies.append(result.parent_expansion_latency_ms)

            if result.generation_latency_ms is not None:
                generation_latencies.append(result.generation_latency_ms)

            if result.rerank_candidate_count > 0:
                reranker_calls += 1

            if result.rerank_fallback_used:
                reranker_fallbacks += 1

            cited = [citation.document_title for citation in result.citations]
            retrieved = list(result.retrieved_titles)

            insufficient = is_insufficient_evidence_answer(result.answer)
            expected = set(case.expected_documents)

            if case.answerable and expected:
                recall_scores.append(
                    recall_at_k(
                        retrieved=retrieved,
                        relevant=expected,
                        k=5,
                    )
                )

                rr_scores.append(
                    reciprocal_rank(
                        retrieved=retrieved,
                        relevant=expected,
                    )
                )

                ndcg_scores.append(
                    ndcg_at_k(
                        retrieved=retrieved,
                        relevant=expected,
                        k=5,
                    )
                )

            success = False
            failure_reason = ""

            if case.answerable:
                if insufficient:
                    failure_reason = "Answerable question returned insufficient evidence"
                elif not expected.issubset(set(cited)):
                    failure_reason = "Expected document was not cited"
                elif not result.citations:
                    failure_reason = "Answerable question returned no citations"
                else:
                    success = True

            elif not insufficient:
                failure_reason = "Unanswerable question did not return insufficient evidence"

            elif result.citations:
                failure_reason = "Insufficient-evidence answer returned citations"

            else:
                success = True

            if success:
                passed += 1

            # Day 2 category aggregation.
            category = case.category

            if category not in category_results:
                category_results[category] = {
                    "passed": 0,
                    "total": 0,
                }

            category_results[category]["total"] += 1

            if success:
                category_results[category]["passed"] += 1

            selected_path = result.selected_path or plan.path.value
            executed_path = result.executed_path or plan.path.value

            degradation_reason = getattr(
                result,
                "degradation_reason",
                None,
            )

            degraded = bool(
                getattr(
                    result,
                    "degraded",
                    degradation_reason is not None,
                )
            )

            case_result: dict[str, object] = {
                "index": index,
                "question": case.question,
                "case_id": case.case_id or f"case-{index:03d}",
                "category": case.category,
                "success": success,
                "failure_reason": failure_reason,
                "intent": analysis.intent.value,
                "complexity": analysis.complexity.value,
                "selected_path": selected_path,
                "executed_path": executed_path,
                "expected_path": case.expected_path,
                "techniques": list(result.techniques),
                "retrieved_titles": retrieved,
                "cited_titles": cited,
                "insufficient_evidence": insufficient,
                "latency_ms": {
                    "total": total_latency,
                    "dense": result.dense_latency_ms,
                    "sparse": result.sparse_latency_ms,
                    "fusion": result.fusion_latency_ms,
                    "rerank": result.rerank_latency_ms,
                    "parent_expansion": result.parent_expansion_latency_ms,
                    "generation": result.generation_latency_ms,
                },
                "candidate_counts": {
                    "dense": result.dense_candidate_count,
                    "sparse": result.sparse_candidate_count,
                    "fused": result.fused_candidate_count,
                    "rerank": result.rerank_candidate_count,
                    "final": result.final_result_count,
                },
                "usage": {
                    "input_tokens": getattr(result, "input_tokens", 0) or 0,
                    "output_tokens": getattr(result, "output_tokens", 0) or 0,
                },
                "rerank_fallback_used": result.rerank_fallback_used,
                "degraded": degraded,
                "degradation_reason": degradation_reason,
            }

            per_case_results.append(case_result)

            status = "PASS" if success else "FAIL"

            print()
            print(f"[{index}] {status}")
            print(f"Case ID: {case.case_id or f'case-{index:03d}'}")
            print(f"Category: {case.category}")
            print(f"Question: {case.question}")
            print(f"Retrieval query: {result.retrieval_query}")
            print(f"Rewrite used: {result.rewrite_used}")
            print(f"Techniques: {', '.join(result.techniques) or 'none'}")
            print(f"Expected: {case.expected_documents or None}")
            print(f"Answerable: {case.answerable}")
            print(f"Intent: {analysis.intent.value}")
            print(f"Complexity: {analysis.complexity.value}")
            print(f"Selected path: {selected_path}")
            print(f"Executed path: {executed_path}")
            print(f"Expected path: {case.expected_path}")

            print(f"RAG latency: {total_latency}")
            print(f"Dense latency: {result.dense_latency_ms}")
            print(f"Sparse latency: {result.sparse_latency_ms}")
            print(f"Fusion latency: {result.fusion_latency_ms}")
            print(f"Rerank latency: {result.rerank_latency_ms}")
            print(f"Parent expansion latency: {result.parent_expansion_latency_ms}")
            print(f"Generation latency: {result.generation_latency_ms}")

            print(f"Reranker fallback: {result.rerank_fallback_used}")
            print(f"Input tokens:  {getattr(result, 'input_tokens', 0) or 0}")
            print(f"Output tokens:  {getattr(result, 'output_tokens', 0) or 0}")

            print(f"Insufficient evidence: {insufficient}")
            print(f"Retrieved: {retrieved}")
            print(f"Cited: {cited}")
            print(f"Answer: {result.answer}")

            if degraded:
                print("Degraded: True")
                print(f"Degradation reason: {degradation_reason}")

            if not success:
                print(f"Failure reason: {failure_reason}")

    total = len(cases)

    rag_accuracy = passed / total * 100.0 if total else 0.0

    routing_accuracy = routing_correct / total * 100.0 if total else 0.0

    recall_at_5 = _average(recall_scores)
    mrr = _average(rr_scores)
    ndcg_at_5 = _average(ndcg_scores)

    average_total_latency = _average(total_rag_latencies)
    average_dense_latency = _average(dense_latencies)
    average_sparse_latency = _average(sparse_latencies)
    average_fusion_latency = _average(fusion_latencies)
    average_rerank_latency = _average(rerank_latencies)
    average_parent_latency = _average(parent_latencies)
    average_generation_latency = _average(generation_latencies)

    embedding_metrics = embedding_service.metrics()

    summary: dict[str, object] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "case_set": args.set,
        "mode": args.mode,
        "quality": {
            "passed": passed,
            "total": total,
            "rag_accuracy_percent": rag_accuracy,
            "routing_correct": routing_correct,
            "routing_accuracy_percent": routing_accuracy,
            "recall_at_5": recall_at_5,
            "mrr": mrr,
            "ndcg_at_5": ndcg_at_5,
        },
        "categories": category_results,
        "latency_ms": {
            "average_total_rag": average_total_latency,
            "average_dense": average_dense_latency,
            "average_sparse": average_sparse_latency,
            "average_fusion": average_fusion_latency,
            "average_rerank": average_rerank_latency,
            "average_parent_expansion": average_parent_latency,
            "average_generation": average_generation_latency,
            "embedding_total": embedding_metrics.total_latency_ms,
            "generation_provider_total": (generation_provider.total_latency_ms),
        },
        "providers": {
            "embedding_model": embedding_service.model,
            "generation_provider": "openai",
        },
        "usage": {
            "embedding_api_calls": embedding_metrics.api_calls,
            "texts_embedded": embedding_metrics.texts_embedded,
            "generation_calls": generation_provider.calls,
            "reranker_calls": reranker_calls,
            "input_tokens": generation_provider.input_tokens,
            "output_tokens": generation_provider.output_tokens,
        },
        "fallbacks": {
            "reranker": reranker_fallbacks,
        },
        "cases": per_case_results,
    }

    print()
    print("=" * 40)
    print("SentinelIQ RAG Evaluation")
    print("=" * 40)

    print(f"Case set: {args.set}")
    print(f"Mode: {args.mode}")
    print(f"Passed: {passed}/{total}")
    print(f"RAG accuracy: {rag_accuracy:.1f}%")
    print(f"Routing accuracy: {routing_correct}/{total}")

    print()
    print("Category Results")
    print("=" * 40)

    for category, counts in sorted(category_results.items()):
        category_passed = counts["passed"]
        category_total = counts["total"]

        accuracy = category_passed / category_total * 100.0 if category_total else 0.0

        print(f"{category}: {category_passed}/{category_total} ({accuracy:.1f}%)")

    print()
    print("Retrieval Evaluation")
    print("=" * 40)

    if recall_at_5 is not None:
        print(f"Recall@5: {recall_at_5:.3f}")

    if mrr is not None:
        print(f"MRR: {mrr:.3f}")

    if ndcg_at_5 is not None:
        print(f"nDCG@5: {ndcg_at_5:.3f}")

    print()
    print("Latency")
    print("=" * 40)

    print(f"Average total RAG latency: {average_total_latency}")
    print(f"Average dense latency: {average_dense_latency}")
    print(f"Average sparse latency: {average_sparse_latency}")
    print(f"Average fusion latency: {average_fusion_latency}")
    print(f"Average rerank latency: {average_rerank_latency}")
    print(f"Average parent expansion latency: {average_parent_latency}")
    print(f"Average generation latency: {average_generation_latency}")

    print()
    print("Provider Usage")
    print("=" * 40)

    print(f"Embedding API calls: {embedding_metrics.api_calls}")
    print(f"Texts embedded: {embedding_metrics.texts_embedded}")
    print(f"Generation-provider calls: {generation_provider.calls}")
    print(f"Reranker calls: {reranker_calls}")
    print(f"Reranker fallbacks: {reranker_fallbacks}")
    print(f"Input tokens: {generation_provider.input_tokens}")
    print(f"Output tokens: {generation_provider.output_tokens}")

    if args.output_json is not None:
        args.output_json.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        args.output_json.write_text(
            json.dumps(summary, indent=2),
            encoding="utf-8",
        )

        print()
        print(f"Saved evaluation JSON: {args.output_json}")


if __name__ == "__main__":
    main()
