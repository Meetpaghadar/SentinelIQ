import json
from pathlib import Path

SOURCE = Path("artifacts/day4_evidence_jev.json")
OUTPUT = Path("artifacts/day4_evidence_policy.json")

RELEASE_THRESHOLD = 0.80
CONFLICT_THRESHOLDS = [0.80, 0.70, 0.65, 0.60, 0.50]


def evaluate_policy(
    rows: list[dict],
    conflict_threshold: float,
) -> dict:
    evaluated = []

    for row in rows:
        expected = row["expected_trust_state"]
        original = row["predicted_trust_state"]

        choice = row.get("raw_choice")
        confidence = row.get("confidence")

        predicted = original
        released = row["released_original"]

        # Only reconsider low-confidence conflict decisions.
        # Never override structural citation validation.
        if (
            row.get("reason") == "low_verification_confidence"
            and choice == "conflicting"
            and confidence is not None
            and confidence >= conflict_threshold
        ):
            predicted = "conflicting"
            released = False

        evaluated.append(
            {
                "case_id": row["case_id"],
                "expected": expected,
                "original": original,
                "predicted": predicted,
                "confidence": confidence,
                "expected_release": row["expected_release"],
                "released": released,
                "changed": predicted != original,
            }
        )

    total = len(evaluated)

    conflicts = [r for r in evaluated if r["expected"] == "conflicting"]

    predicted_conflicts = [r for r in evaluated if r["predicted"] == "conflicting"]

    unsafe = [r for r in evaluated if not r["expected_release"]]

    true_positive = sum(r["predicted"] == "conflicting" for r in conflicts)

    false_positive = sum(r["expected"] != "conflicting" for r in predicted_conflicts)

    unsafe_releases = sum(r["released"] for r in unsafe)

    release_correct = sum(r["expected_release"] == r["released"] for r in evaluated)

    trust_correct = sum(r["expected"] == r["predicted"] for r in evaluated)

    return {
        "release_threshold": RELEASE_THRESHOLD,
        "conflict_threshold": conflict_threshold,
        "total_cases": total,
        "release_accuracy": release_correct / total,
        "trust_accuracy": trust_correct / total,
        "conflict_recall": (true_positive / len(conflicts) if conflicts else None),
        "conflict_precision": (
            true_positive / len(predicted_conflicts) if predicted_conflicts else None
        ),
        "true_conflicts_detected": true_positive,
        "false_conflict_detections": false_positive,
        "unsafe_releases": unsafe_releases,
        "unsafe_detection_recall": (
            (len(unsafe) - unsafe_releases) / len(unsafe) if unsafe else None
        ),
        "external_api_calls": 0,
        "changed_cases": [r for r in evaluated if r["changed"]],
        "incorrect_trust_cases": [r for r in evaluated if r["expected"] != r["predicted"]],
    }


def passes_gates(result: dict) -> bool:
    return (
        result["release_accuracy"] >= 0.90
        and result["trust_accuracy"] >= 0.90
        and result["conflict_recall"] >= 0.90
        and result["unsafe_detection_recall"] >= 0.90
        and result["unsafe_releases"] == 0
        and result["false_conflict_detections"] == 0
    )


def main() -> None:
    artifact = json.loads(SOURCE.read_text(encoding="utf-8-sig"))

    rows = artifact["results"]

    assert len(rows) == 30, "Unexpected benchmark size"
    assert artifact["summary"]["provider_errors"] == 0

    results = [evaluate_policy(rows, threshold) for threshold in CONFLICT_THRESHOLDS]

    baseline = results[0]
    summary = artifact["summary"]

    assert baseline["release_accuracy"] == summary["release_decision_accuracy"]
    assert baseline["trust_accuracy"] == summary["trust_classification_accuracy"]
    assert baseline["conflict_recall"] == summary["conflict_detection_recall"]

    print("=" * 90)
    print("E3 - OFFLINE CONFIDENCE POLICY ABLATION")
    print("=" * 90)

    print(
        f"{'Threshold':>10}"
        f"{'Release':>12}"
        f"{'Trust':>12}"
        f"{'Conflict R':>13}"
        f"{'Conflict P':>13}"
        f"{'Unsafe':>9}"
        f"{'Gate':>9}"
    )

    for result in results:
        result["passes_gates"] = passes_gates(result)

        print(
            f"{result['conflict_threshold']:>10.2f}"
            f"{result['release_accuracy']:>12.2%}"
            f"{result['trust_accuracy']:>12.2%}"
            f"{result['conflict_recall']:>13.2%}"
            f"{result['conflict_precision']:>13.2%}"
            f"{result['unsafe_releases']:>9}"
            f"{'PASS' if result['passes_gates'] else 'FAIL':>9}"
        )

    eligible = [result for result in results if result["passes_gates"]]

    # Select the most conservative tested threshold
    # that satisfies every acceptance criterion.
    recommended = max(
        eligible,
        key=lambda r: r["conflict_threshold"],
        default=None,
    )

    print("\n" + "=" * 90)
    print("POLICY RECOMMENDATION")
    print("=" * 90)

    if recommended:
        print(
            "Conflict threshold:",
            recommended["conflict_threshold"],
        )
        print("Release threshold:", RELEASE_THRESHOLD)

        print("\nChanged cases:")

        for row in recommended["changed_cases"]:
            print(
                f"{row['case_id']} | "
                f"{row['original']} -> "
                f"{row['predicted']} | "
                f"Confidence: {row['confidence']}"
            )

        print("\nRemaining trust mismatches:")

        for row in recommended["incorrect_trust_cases"]:
            print(f"{row['case_id']} | Expected: {row['expected']} | Predicted: {row['predicted']}")

    else:
        print("NO-GO: No tested policy satisfies all gates.")

    output = {
        "mode": "E3_offline_confidence_policy_ablation",
        "source": str(SOURCE),
        "external_api_calls": 0,
        "results": results,
        "recommended_policy": recommended,
        "limitations": [
            "Offline replay of existing Jev decisions.",
            "Threshold selection uses development cases.",
            "Independent validation required.",
            "Confidence scores are not calibrated probabilities.",
        ],
    }

    OUTPUT.write_text(
        json.dumps(output, indent=2),
        encoding="utf-8",
    )

    print("\nExternal API calls: 0")
    print("Saved:", OUTPUT)


if __name__ == "__main__":
    main()
