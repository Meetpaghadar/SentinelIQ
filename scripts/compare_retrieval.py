import json
from pathlib import Path

ARTIFACTS = Path("artifacts")
MODES = ("baseline", "rewrite", "multi", "hyde", "fusion")


def main() -> None:
    reports = {
        mode: json.loads((ARTIFACTS / f"day2_{mode}.json").read_text(encoding="utf-8"))
        for mode in MODES
    }

    baseline = reports["baseline"]
    baseline_cases = [(case["case_id"], case["question"]) for case in baseline["cases"]]

    results = {}

    for mode, report in reports.items():
        cases = [(case["case_id"], case["question"]) for case in report["cases"]]

        if cases != baseline_cases:
            raise ValueError(f"Benchmark mismatch: {mode}")

        quality = report["quality"]
        latency = report["latency_ms"]
        usage = report["usage"]

        results[mode] = {
            "quality": quality,
            "categories": report["categories"],
            "latency_ms": latency,
            "usage": usage,
            "fallbacks": report["fallbacks"],
            "failed_cases": [case["case_id"] for case in report["cases"] if not case["success"]],
            "accuracy_delta_pp": (
                quality["rag_accuracy_percent"] - baseline["quality"]["rag_accuracy_percent"]
            ),
            "latency_delta_percent": (
                latency["average_total_rag"] / baseline["latency_ms"]["average_total_rag"] - 1
            )
            * 100,
        }

        print(
            f"{mode:10} | "
            f"{quality['passed']}/{quality['total']} | "
            f"{quality['rag_accuracy_percent']:.1f}% | "
            f"{latency['average_total_rag'] / 1000:.2f}s | "
            f"LLM calls: {usage['generation_calls']}"
        )

    summary = {
        "benchmark_cases": len(baseline_cases),
        "configurations_evaluated": len(MODES),
        "total_evaluations": len(baseline_cases) * len(MODES),
        "results": results,
        "decision": {
            "default": "baseline",
            "enabled": [
                "dense",
                "bm25",
                "rrf",
                "rerank",
                "parent_expansion",
            ],
            "disabled_by_default": [
                "rewrite",
                "multi_query",
                "hyde",
                "rag_fusion",
            ],
            "reason": (
                "Baseline achieved the highest benchmark pass rate and lowest average latency."
            ),
        },
        "limitations": [
            "Document-level retrieval metrics",
            "Citation coverage is not claim-level correctness",
            "Single run per configuration",
            "Small benchmark and limited corpus",
            "Routing accuracy requires independent validation",
        ],
    }

    output = ARTIFACTS / "RETRIEVAL_ABLATION_RESULTS.json"
    output.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"\nSaved: {output}")


if __name__ == "__main__":
    main()
