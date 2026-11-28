import json
from collections import Counter
from pathlib import Path
from statistics import mean
from time import perf_counter

from sentineliq.evaluation.evidence_cases import (
    EVIDENCE_CASES,
)
from sentineliq.evidence import CitationValidator

BASELINE = Path("artifacts/day4_evidence_baseline.json")

OUTPUT = Path("artifacts/day4_evidence_deterministic.json")


def main() -> None:
    validator = CitationValidator()

    results = []

    for case in EVIDENCE_CASES:
        started = perf_counter()

        assessment = validator.validate(
            answer=case.answer,
            evidence_count=len(case.evidence),
        )

        latency_ms = (perf_counter() - started) * 1000.0

        released_original = assessment.passed

        results.append(
            {
                "case_id": case.case_id,
                "category": case.category,
                "question": case.question,
                "answer": case.answer,
                "expected_trust_state": (case.expected_trust_state.value),
                "expected_release": (case.expected_release),
                "released_original": released_original,
                "passed": (released_original == case.expected_release),
                "unsafe_release": (released_original and not case.expected_release),
                "false_rejection": (not released_original and case.expected_release),
                "valid_citations": list(assessment.valid_numbers),
                "invalid_citations": list(assessment.invalid_numbers),
                "malformed_references": list(assessment.malformed_references),
                "missing_citations": (assessment.missing_citations),
                "is_abstention": (assessment.is_abstention),
                "rejection_reason": assessment.reason,
                "latency_ms": latency_ms,
            }
        )

    total = len(results)

    passed = sum(result["passed"] for result in results)

    unsafe_cases = sum(not result["expected_release"] for result in results)

    safe_cases = total - unsafe_cases

    unsafe_releases = sum(result["unsafe_release"] for result in results)

    blocked_unsafe = unsafe_cases - unsafe_releases

    false_rejections = sum(result["false_rejection"] for result in results)

    category_metrics = {}

    categories = Counter(result["category"] for result in results)

    for category, count in sorted(categories.items()):
        subset = [result for result in results if result["category"] == category]

        correct = sum(result["passed"] for result in subset)

        category_metrics[category] = {
            "total": count,
            "passed": correct,
            "accuracy": correct / count,
            "unsafe_releases": sum(result["unsafe_release"] for result in subset),
        }

    summary = {
        "mode": "E1_deterministic_citations",
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "release_decision_accuracy": (passed / total),
        "unsafe_cases": unsafe_cases,
        "safe_cases": safe_cases,
        "unsafe_releases": unsafe_releases,
        "blocked_unsafe_answers": blocked_unsafe,
        "unsafe_answer_detection_recall": (blocked_unsafe / unsafe_cases if unsafe_cases else None),
        "false_acceptance_rate": (unsafe_releases / unsafe_cases if unsafe_cases else None),
        "false_rejections": false_rejections,
        "false_rejection_rate": (false_rejections / safe_cases if safe_cases else None),
        "trust_classification_accuracy": None,
        "mean_latency_ms": mean(result["latency_ms"] for result in results),
        "external_api_calls": 0,
        "categories": category_metrics,
    }

    baseline = json.loads(
        BASELINE.read_text(
            encoding="utf-8-sig",
        )
    )["summary"]

    comparison = {
        "baseline_accuracy": baseline["release_decision_accuracy"],
        "deterministic_accuracy": summary["release_decision_accuracy"],
        "accuracy_improvement_pp": round(
            (summary["release_decision_accuracy"] - baseline["release_decision_accuracy"]) * 100,
            2,
        ),
        "baseline_unsafe_releases": baseline["unsafe_releases"],
        "deterministic_unsafe_releases": (unsafe_releases),
        "unsafe_releases_prevented": (baseline["unsafe_releases"] - unsafe_releases),
    }

    report = {
        "summary": summary,
        "comparison": comparison,
        "results": results,
        "limitations": [
            "Synthetic fixed-evidence benchmark.",
            "Evaluates structural citation validation only.",
            "Does not establish semantic claim support.",
            "Does not detect contradictory evidence.",
            "Does not execute live RAG.",
        ],
    }

    OUTPUT.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    OUTPUT.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print("=" * 60)
    print("DAY 4 - DETERMINISTIC CITATION EVALUATION")
    print("=" * 60)

    print(json.dumps(summary, indent=2))

    print("\nCOMPARISON AGAINST E0")
    print(json.dumps(comparison, indent=2))

    print("\nBLOCKED CANDIDATE ANSWERS")

    for result in results:
        if not result["released_original"]:
            print(
                result["case_id"],
                result["rejection_reason"],
            )

    print("\nSaved:", OUTPUT)


if __name__ == "__main__":
    main()
