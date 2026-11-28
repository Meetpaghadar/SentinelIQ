import json
from pathlib import Path

ARTIFACTS = Path("artifacts")


def load_json(filename: str):
    path = ARTIFACTS / filename

    raw = path.read_bytes()

    encodings = (
        ("utf-16",)
        if raw.startswith((b"\xff\xfe", b"\xfe\xff"))
        else ("utf-8-sig", "cp1252", "latin-1")
    )

    for encoding in encodings:
        try:
            content = raw.decode(encoding)
            data = json.loads(content)

            print(f"Loaded {filename} using {encoding}")

            return data

        except (UnicodeDecodeError, json.JSONDecodeError):
            continue

    raise ValueError(f"Unable to decode valid JSON from {path}")


def main() -> None:
    deterministic_v1 = load_json(
        "day3_routing_deterministic.json"
    )

    deterministic_v2 = load_json(
        "day3_routing_deterministic_v2.json"
    )

    jev_benchmark = load_json(
        "day3_routing_jev.json"
    )

    live_validation = load_json(
        "day3_live_validation.json"
    )

    final_validation = load_json(
        "day3_final_validation.json"
    )

    original_fast = next(
        case
        for case in live_validation
        if case["id"] == "V01"
    )

    optimized_fast = next(
        case
        for case in final_validation
        if case["id"] == "FINAL_FAST"
    )

    final_normal = next(
        case
        for case in final_validation
        if case["id"] == "FINAL_NORMAL"
    )

    before_ms = original_fast["latency_ms"]
    after_ms = optimized_fast["total_latency_ms"]

    report = {
        "experiment": "Day 3 - Adaptive Query Intelligence",
        "project": "SentinelIQ",
        "development_benchmark": {
            "case_count": 30,
            "deterministic_v1": deterministic_v1,
            "deterministic_v2": deterministic_v2,
            "jev_with_original_analyzer": jev_benchmark,
        },
        "live_validation": {
            "cases": live_validation,
            "separately_verified_factual_case": {
                "id": "V02",
                "routing_choice": "normal",
                "routing_source": "jev",
                "routing_confidence": 1.0,
                "citation_count": 4,
                "latency_ms": None,
            },
        },
        "final_runtime_validation": final_validation,
        "fast_path_optimization": {
            "before_latency_ms": before_ms,
            "after_latency_ms": after_ms,
            "latency_reduction_pct": round(
                (1 - after_ms / before_ms) * 100,
                2,
            ),
            "speedup": round(before_ms / after_ms, 2),
            "routing_calls_before": 1,
            "routing_calls_after": (
                optimized_fast["routing_api_calls"]
            ),
            "measurement_type": (
                "Single-request before-and-after comparison"
            ),
        },
        "final_normal_routing_metrics": {
            "model": final_normal["routing_model"],
            "input_tokens": (
                final_normal["routing_input_tokens"]
            ),
            "output_tokens": (
                final_normal["routing_output_tokens"]
            ),
            "routing_latency_ms": (
                final_normal["routing_latency_ms"]
            ),
            "routing_api_calls": (
                final_normal["routing_api_calls"]
            ),
            "end_to_end_latency_ms": (
                final_normal["total_latency_ms"]
            ),
        },
        "frozen_policy": {
            "conversation_route": "deterministic",
            "knowledge_route": "jev",
            "fallback": "deterministic_v2",
            "minimum_confidence": 0.6,
            "maximum_routing_calls_per_query": 1,
            "conversation_routing_calls": 0,
            "conversation_retrieval_calls": 0,
            "conversation_generation_calls": 0,
            "default_retrieval": [
                "dense",
                "sparse",
                "rrf",
                "reranking",
                "parent_expansion",
            ],
            "disabled_by_default": [
                "rewrite",
                "multi_query",
                "hyde",
                "rag_fusion",
            ],
            "authorization": "deterministic",
        },
        "limitations": [
            "Development benchmark contains only 30 cases.",
            "Historical Jev benchmark used the original analyzer.",
            "Final optimized policy has not been benchmarked "
            "again on all 30 development cases.",
            "Live validation is a small smoke-test evaluation.",
            "FAST latency comparison uses single measurements.",
            "FAST end-to-end latency requires further profiling.",
            "Temporal, graph and SQL execution remain pending.",
            "Claim-level evidence verification remains pending.",
            "Monetary API costs have not been verified.",
            "Existing SQLAlchemy warnings remain unresolved.",
            "Some live artifacts contain encoding corruption.",
            "Original port 8000 conflict remains unresolved.",
        ],
    }

    output = ARTIFACTS / "ROUTING_ABLATION_RESULTS.json"

    output.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print("=" * 60)
    print("DAY 3 ROUTING EXPERIMENT CONSOLIDATED")
    print("=" * 60)
    print("Deterministic V1: 70.00%")
    print("Deterministic V2: 76.67%")
    print("Jev development benchmark: 93.33%")
    print("Live routing smoke test: 6/6")
    print(
        "FAST latency reduction:",
        report["fast_path_optimization"][
            "latency_reduction_pct"
        ],
        "%",
    )
    print(
        "FAST speedup:",
        report["fast_path_optimization"]["speedup"],
        "x",
    )
    print("Saved:", output)


if __name__ == "__main__":
    main()