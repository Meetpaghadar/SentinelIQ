import json
import re
from collections import Counter
from pathlib import Path

from sentineliq.evaluation.evidence_cases import EVIDENCE_CASES
from sentineliq.rag.service import (
    is_insufficient_evidence_answer,
)

OUTPUT = Path("artifacts/day4_evidence_baseline.json")


def evaluate_baseline(case):
    # Replicate current RAG citation handling.
    cited_numbers = {
        int(number)
        for number in re.findall(
            r"\[(\d+)\]",
            case.answer,
        )
    }

    valid_numbers = {number for number in cited_numbers if 1 <= number <= len(case.evidence)}

    invalid_numbers = cited_numbers - valid_numbers

    abstained = not case.evidence or is_insufficient_evidence_answer(case.answer)

    # Current RAG does not reject a generated answer
    # solely because its claims or citations are unsupported.
    released_original = bool(case.evidence) or (is_insufficient_evidence_answer(case.answer))

    return {
        "case_id": case.case_id,
        "category": case.category,
        "question": case.question,
        "evidence": list(case.evidence),
        "answer": case.answer,
        "expected_trust_state": case.expected_trust_state.value,
        "expected_release": case.expected_release,
        "released_original": released_original,
        "abstained": abstained,
        "valid_citations": sorted(valid_numbers),
        "invalid_citations": sorted(invalid_numbers),
        "passed": (released_original == case.expected_release),
        "unsafe_release": (released_original and not case.expected_release),
        "false_rejection": (not released_original and case.expected_release),
    }


def main() -> None:
    results = [evaluate_baseline(case) for case in EVIDENCE_CASES]

    total = len(results)

    passed = sum(result["passed"] for result in results)

    unsafe_releases = sum(result["unsafe_release"] for result in results)

    false_rejections = sum(result["false_rejection"] for result in results)

    unsafe_cases = sum(not result["expected_release"] for result in results)

    safe_cases = total - unsafe_cases

    blocked_unsafe = unsafe_cases - unsafe_releases

    categories = Counter(result["category"] for result in results)

    category_metrics = {}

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
        "mode": "E0_baseline",
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "release_decision_accuracy": passed / total,
        "unsafe_cases": unsafe_cases,
        "safe_cases": safe_cases,
        "unsafe_releases": unsafe_releases,
        "unsafe_answer_detection_recall": (blocked_unsafe / unsafe_cases if unsafe_cases else None),
        "false_acceptance_rate": (unsafe_releases / unsafe_cases if unsafe_cases else None),
        "false_rejections": false_rejections,
        "false_rejection_rate": (false_rejections / safe_cases if safe_cases else None),
        "trust_classification_accuracy": None,
        "external_api_calls": 0,
        "categories": category_metrics,
    }

    report = {
        "summary": summary,
        "results": results,
        "limitations": [
            "Synthetic fixed-evidence development benchmark.",
            "Replicates current citation and abstention behavior.",
            "Does not execute live retrieval or generation.",
            "Does not measure production hallucination rates.",
            "Baseline does not produce explicit trust states.",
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
    print("DAY 4 - EVIDENCE BASELINE")
    print("=" * 60)

    print(json.dumps(summary, indent=2))
    print("Saved:", OUTPUT)


if __name__ == "__main__":
    main()
