import argparse
import json
import os
from collections import Counter
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from dotenv import load_dotenv
from routing_cases import ROUTING_CASES

from sentineliq.decision import JevDecisionProvider
from sentineliq.querying import QueryAnalyzer, QueryPlanner


def evaluate(mode: str) -> dict:
    analyzer = QueryAnalyzer()

    if mode == "jev":
        load_dotenv(override=True)

        api_key = os.getenv("SENTINELIQ_JEV_API_KEY", "").strip()

        if not api_key:
            raise RuntimeError("Jev API key is not configured")

        planner = QueryPlanner(
            decision_provider=JevDecisionProvider(
                api_key=api_key,
                timeout_seconds=30.0,
            )
        )
    else:
        planner = QueryPlanner()

    results = []

    for case in ROUTING_CASES:
        started = perf_counter()

        analysis = analyzer.analyze(case.query)
        plan = planner.plan(analysis)

        latency_ms = (perf_counter() - started) * 1000

        path_correct = plan.path == case.expected_path

        strategy_correct = plan.strategies == case.expected_strategies

        passed = path_correct and strategy_correct

        result = {
            "case_id": case.case_id,
            "category": case.category,
            "query": case.query,
            "intent": analysis.intent.value,
            "complexity": analysis.complexity.value,
            "expected_path": case.expected_path.value,
            "selected_path": plan.path.value,
            "expected_strategies": [strategy.value for strategy in case.expected_strategies],
            "selected_strategies": [strategy.value for strategy in plan.strategies],
            "path_correct": path_correct,
            "strategy_correct": strategy_correct,
            "passed": passed,
            "latency_ms": latency_ms,
            "routing_source": plan.routing_source,
            "routing_choice": plan.routing_choice,
            "routing_confidence": plan.routing_confidence,
            "routing_fallback_reason": plan.routing_fallback_reason,
        }

        results.append(result)

        status = "PASS" if passed else "FAIL"

        print(
            f"[{case.case_id}] {status} | "
            f"Expected: {case.expected_path.value} | "
            f"Selected: {plan.path.value} | "
            f"{latency_ms:.2f} ms"
        )

        if not passed:
            print(f"  Query: {case.query}")
            print(f"  Expected strategies: {result['expected_strategies']}")
            print(f"  Selected strategies: {result['selected_strategies']}")

    total = len(results)

    path_correct = sum(r["path_correct"] for r in results)
    strategy_correct = sum(r["strategy_correct"] for r in results)
    passed = sum(r["passed"] for r in results)

    path_rank = {
        "fast": 0,
        "normal": 1,
        "deep": 2,
    }

    under_routed = sum(
        path_rank[r["selected_path"]] < path_rank[r["expected_path"]] for r in results
    )

    over_routed = sum(
        path_rank[r["selected_path"]] > path_rank[r["expected_path"]] for r in results
    )

    categories = {}

    for category in sorted({r["category"] for r in results}):
        rows = [r for r in results if r["category"] == category]

        categories[category] = {
            "total": len(rows),
            "passed": sum(r["passed"] for r in rows),
            "accuracy": sum(r["passed"] for r in rows) / len(rows),
        }

    summary = {
        "mode": mode,
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "path_accuracy": path_correct / total,
        "strategy_accuracy": strategy_correct / total,
        "joint_accuracy": passed / total,
        "under_routed": under_routed,
        "over_routed": over_routed,
        "mean_latency_ms": mean(r["latency_ms"] for r in results),
        "median_latency_ms": median(r["latency_ms"] for r in results),
        "categories": categories,
        "routing_sources": dict(Counter(r["routing_source"] for r in results)),
        "fallback_reasons": dict(
            Counter(
                r["routing_fallback_reason"]
                for r in results
                if r["routing_fallback_reason"] is not None
            )
        ),
        "jev_accepted": sum(r["routing_source"] == "jev" for r in results),
        "jev_fallbacks": sum(r["routing_source"] == "deterministic_fallback" for r in results),
        "mean_jev_confidence": mean(
            r["routing_confidence"] for r in results if r["routing_source"] == "jev"
        )
        if any(r["routing_source"] == "jev" for r in results)
        else None,
    }

    return {
        "summary": summary,
        "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        choices=["deterministic", "jev"],
        default="deterministic",
    )

    parser.add_argument(
        "--output-json",
        type=Path,
        required=True,
    )

    args = parser.parse_args()

    report = evaluate(args.mode)

    args.output_json.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    args.output_json.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )

    print("\n" + "=" * 60)
    print("ROUTING EVALUATION SUMMARY")
    print("=" * 60)

    print(json.dumps(report["summary"], indent=2))

    print(f"\nSaved: {args.output_json}")


if __name__ == "__main__":
    main()
