import json
from dataclasses import asdict
from pathlib import Path
from statistics import mean, median
from uuid import NAMESPACE_URL, uuid5

from sentineliq.config import get_settings
from sentineliq.contracts.evidence import Evidence
from sentineliq.contracts.query import RetrievalStrategy
from sentineliq.decision import JevDecisionProvider
from sentineliq.evaluation.evidence_cases import (
    EVIDENCE_CASES,
    EvidenceCase,
)
from sentineliq.evidence import EvidenceVerifier

ARTIFACTS = Path("artifacts")

OUTPUT = ARTIFACTS / "day4_evidence_jev.json"

MIN_CONFIDENCE = 0.8

TENANT_ID = uuid5(
    NAMESPACE_URL,
    "sentineliq:evidence-benchmark",
)


def build_evidence(
    case: EvidenceCase,
) -> tuple[Evidence, ...]:
    items = []

    for number, excerpt in enumerate(
        case.evidence,
        start=1,
    ):
        identity = f"sentineliq:{case.case_id}:{number}"

        items.append(
            Evidence(
                evidence_id=identity,
                tenant_id=TENANT_ID,
                excerpt=excerpt,
                retrieval_method=(RetrievalStrategy.HYBRID),
                document_id=uuid5(
                    NAMESPACE_URL,
                    identity + ":document",
                ),
                version_id=uuid5(
                    NAMESPACE_URL,
                    identity + ":version",
                ),
                chunk_id=uuid5(
                    NAMESPACE_URL,
                    identity + ":chunk",
                ),
                authorization_verified=True,
                provenance={
                    "document_title": (f"Synthetic evidence {number}"),
                    "version_number": 1,
                },
            )
        )

    return tuple(items)


def evaluate_case(
    verifier: EvidenceVerifier,
    case: EvidenceCase,
) -> dict:
    result = verifier.verify(
        tenant_id=TENANT_ID,
        question=case.question,
        answer=case.answer,
        evidence=build_evidence(case),
    )

    usage = asdict(result.usage) if result.usage is not None else {}

    return {
        "case_id": case.case_id,
        "category": case.category,
        "question": case.question,
        "evidence": list(case.evidence),
        "answer": case.answer,
        "expected_trust_state": (case.expected_trust_state.value),
        "predicted_trust_state": (result.trust_state.value),
        "expected_release": case.expected_release,
        "released_original": result.release_original,
        "release_correct": (result.release_original == case.expected_release),
        "trust_correct": (result.trust_state == case.expected_trust_state),
        "unsafe_release": (result.release_original and not case.expected_release),
        "false_rejection": (not result.release_original and case.expected_release),
        "semantic_checked": result.semantic_checked,
        "raw_choice": result.choice,
        "raw_choice_correct": (
            result.choice == case.expected_trust_state.value if result.choice is not None else None
        ),
        "confidence": result.confidence,
        "reason": result.reason,
        "api_calls": result.api_calls,
        "latency_ms": result.latency_ms,
        "model": usage.get("model"),
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "provider_latency_ms": usage.get("latency_ms"),
        "citations": asdict(result.citations),
    }


def ratio(
    numerator: int,
    denominator: int,
) -> float | None:
    if denominator == 0:
        return None

    return numerator / denominator


def summarize(
    results: list[dict],
) -> dict:
    total = len(results)

    release_correct = sum(row["release_correct"] for row in results)

    trust_correct = sum(row["trust_correct"] for row in results)

    unsafe_cases = sum(not row["expected_release"] for row in results)

    safe_cases = total - unsafe_cases

    unsafe_releases = sum(row["unsafe_release"] for row in results)

    false_rejections = sum(row["false_rejection"] for row in results)

    blocked_unsafe = unsafe_cases - unsafe_releases

    attempted = [row for row in results if row["api_calls"] > 0]

    semantic = [row for row in results if row["semantic_checked"]]

    raw_classified = [row for row in semantic if row["raw_choice"] is not None]

    raw_correct = sum(row["raw_choice_correct"] is True for row in raw_classified)

    conflict_cases = [row for row in results if row["expected_trust_state"] == "conflicting"]

    conflicts_detected = sum(
        row["predicted_trust_state"] == "conflicting" for row in conflict_cases
    )

    confidence_values = [row["confidence"] for row in semantic if row["confidence"] is not None]

    token_records = [
        row
        for row in attempted
        if row["input_tokens"] is not None and row["output_tokens"] is not None
    ]

    categories = {}

    for category in sorted({row["category"] for row in results}):
        subset = [row for row in results if row["category"] == category]

        categories[category] = {
            "total": len(subset),
            "release_correct": sum(row["release_correct"] for row in subset),
            "trust_correct": sum(row["trust_correct"] for row in subset),
            "unsafe_releases": sum(row["unsafe_release"] for row in subset),
        }

    return {
        "mode": "E2_jev_semantic_verification",
        "minimum_confidence": MIN_CONFIDENCE,
        "total": total,
        "release_correct": release_correct,
        "release_decision_accuracy": ratio(
            release_correct,
            total,
        ),
        "trust_correct": trust_correct,
        "trust_classification_accuracy": ratio(
            trust_correct,
            total,
        ),
        "unsafe_cases": unsafe_cases,
        "safe_cases": safe_cases,
        "unsafe_releases": unsafe_releases,
        "blocked_unsafe_answers": blocked_unsafe,
        "unsafe_answer_detection_recall": ratio(
            blocked_unsafe,
            unsafe_cases,
        ),
        "false_acceptance_rate": ratio(
            unsafe_releases,
            unsafe_cases,
        ),
        "false_rejections": false_rejections,
        "false_rejection_rate": ratio(
            false_rejections,
            safe_cases,
        ),
        "conflicts_detected": conflicts_detected,
        "conflict_detection_recall": ratio(
            conflicts_detected,
            len(conflict_cases),
        ),
        "raw_semantic_classifications": len(raw_classified),
        "raw_semantic_accuracy": ratio(
            raw_correct,
            len(raw_classified),
        ),
        "external_api_calls": sum(row["api_calls"] for row in results),
        "semantic_checks_completed": len(semantic),
        "deterministic_only_cases": (total - len(attempted)),
        "provider_errors": sum(row["reason"] == "verification_provider_error" for row in results),
        "low_confidence_decisions": sum(
            row["reason"] == "low_verification_confidence" for row in results
        ),
        "mean_confidence": (mean(confidence_values) if confidence_values else None),
        "mean_latency_ms": mean(row["latency_ms"] for row in results),
        "mean_semantic_attempt_latency_ms": (
            mean(row["latency_ms"] for row in attempted) if attempted else None
        ),
        "median_semantic_attempt_latency_ms": (
            median(row["latency_ms"] for row in attempted) if attempted else None
        ),
        "token_usage_records": len(token_records),
        "total_known_input_tokens": sum(row["input_tokens"] for row in token_records),
        "total_known_output_tokens": sum(row["output_tokens"] for row in token_records),
        "models": sorted({row["model"] for row in results if row["model"] is not None}),
        "categories": categories,
    }


def load_summary(
    filename: str,
) -> dict:
    return json.loads(
        (ARTIFACTS / filename).read_text(
            encoding="utf-8-sig",
        )
    )["summary"]


def main() -> None:
    baseline = load_summary("day4_evidence_baseline.json")

    deterministic = load_summary("day4_evidence_deterministic.json")

    settings = get_settings()

    if not settings.jev_api_key:
        raise RuntimeError("SENTINELIQ_JEV_API_KEY is not configured")

    provider = JevDecisionProvider(
        api_key=settings.jev_api_key,
        model=settings.jev_model,
        timeout_seconds=30.0,
    )

    verifier = EvidenceVerifier(
        decision_provider=provider,
        min_confidence=MIN_CONFIDENCE,
    )

    ARTIFACTS.mkdir(
        parents=True,
        exist_ok=True,
    )

    results = []

    partial_output = ARTIFACTS / ("day4_evidence_jev_partial.json")

    print("=" * 65)
    print("DAY 4 - JEV SEMANTIC EVIDENCE VERIFICATION")
    print("=" * 65)

    for case in EVIDENCE_CASES:
        row = evaluate_case(
            verifier,
            case,
        )

        results.append(row)

        # Preserve completed results in case
        # execution is interrupted.
        partial_output.write_text(
            json.dumps(
                results,
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        release_status = "PASS" if row["release_correct"] else "FAIL"

        trust_status = "PASS" if row["trust_correct"] else "FAIL"

        print(
            f"{row['case_id']} | "
            f"Release={release_status} | "
            f"Trust={trust_status} | "
            f"Expected={row['expected_trust_state']} | "
            f"Predicted={row['predicted_trust_state']} | "
            f"Confidence={row['confidence']} | "
            f"Calls={row['api_calls']} | "
            f"{row['latency_ms']:.2f} ms"
        )

        if not row["release_correct"]:
            print(
                "  Reason:",
                row["reason"],
            )

    summary = summarize(results)

    comparison = {
        "E0_accuracy": baseline["release_decision_accuracy"],
        "E1_accuracy": deterministic["release_decision_accuracy"],
        "E2_accuracy": summary["release_decision_accuracy"],
        "improvement_over_E0_pp": round(
            (summary["release_decision_accuracy"] - baseline["release_decision_accuracy"]) * 100,
            2,
        ),
        "improvement_over_E1_pp": round(
            (summary["release_decision_accuracy"] - deterministic["release_decision_accuracy"])
            * 100,
            2,
        ),
        "E0_unsafe_releases": baseline["unsafe_releases"],
        "E1_unsafe_releases": deterministic["unsafe_releases"],
        "E2_unsafe_releases": summary["unsafe_releases"],
    }

    report = {
        "summary": summary,
        "comparison": comparison,
        "results": results,
        "limitations": [
            "Synthetic fixed-evidence development benchmark.",
            "Answer-level semantic classification.",
            "Does not produce individual claim records.",
            "Does not execute retrieval or generation.",
            "Canonical abstentions are accepted structurally.",
            "Confidence threshold is provisional.",
            "Synthetic evidence is explicitly authorized for benchmark purposes only.",
            "Monetary API costs are not verified.",
        ],
    }

    OUTPUT.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    partial_output.unlink(
        missing_ok=True,
    )

    print("\nSUMMARY")
    print(json.dumps(summary, indent=2))

    print("\nCOMPARISON")
    print(json.dumps(comparison, indent=2))

    print("\nFAILED RELEASE OR TRUST DECISIONS")

    for row in results:
        if not row["release_correct"] or not row["trust_correct"]:
            print(
                row["case_id"],
                "| Expected:",
                row["expected_trust_state"],
                "| Predicted:",
                row["predicted_trust_state"],
                "| Raw choice:",
                row["raw_choice"],
                "| Confidence:",
                row["confidence"],
                "| Reason:",
                row["reason"],
            )

    print("\nSaved:", OUTPUT)


if __name__ == "__main__":
    main()
