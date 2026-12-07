import json
from pathlib import Path


ARTIFACTS = Path("artifacts")

OUTPUT = ARTIFACTS / "EVIDENCE_ABLATION_RESULTS.json"


def load_artifact(filename: str) -> dict | list:
    path = ARTIFACTS / filename

    if not path.exists():
        raise FileNotFoundError(f"Required artifact missing: {path}")

    raw = path.read_bytes()

    for encoding in (
        "utf-8-sig",
        "utf-16",
        "cp1252",
        "latin-1",
    ):
        try:
            return json.loads(raw.decode(encoding))

        except (UnicodeError, json.JSONDecodeError):
            continue

    raise ValueError(f"Unable to decode artifact: {path}")


def main() -> None:
    baseline = load_artifact("day4_evidence_baseline.json")

    deterministic = load_artifact("day4_evidence_deterministic.json")

    semantic = load_artifact("day4_evidence_jev.json")

    policy = load_artifact("day4_evidence_policy.json")

    corrective = load_artifact("day4_corrective_evaluation.json")

    live = load_artifact("day4_live_validation.json")

    targeted = load_artifact("day4_targeted_retest_verified.json")

    claims = load_artifact("day4_claim_evaluation.json")

    report = {
        "project": "SentinelIQ",
        "phase": "Day 4",
        "title": ("Evidence Engine, Semantic Verification and Corrective RAG"),
        "status": "implementation_frozen_with_limitations",
        "quality_gates": {
            "reported_unit_tests_passed": 358,
            "reported_unit_tests_failed": 0,
            "ruff": "passed",
            "pyright": "passed",
        },
        "evidence_ablation": {
            "dataset_size": 30,
            "dataset_type": "synthetic_development_cases",
            "baseline_release_accuracy": 8 / 30,
            "deterministic_release_accuracy": 12 / 30,
            "semantic_release_accuracy": 30 / 30,
            "risk_aware_release_accuracy": 30 / 30,
            "semantic_trust_accuracy": 28 / 30,
            "risk_aware_trust_accuracy": 29 / 30,
            "release_accuracy_improvement_pp": round(
                (30 / 30 - 8 / 30) * 100,
                4,
            ),
            "baseline_unsafe_releases": 22,
            "semantic_unsafe_releases": 0,
            "risk_aware_conflict_recall": 1.0,
            "risk_aware_evaluation_mode": ("offline_policy_replay"),
            "artifacts": {
                "baseline": baseline,
                "deterministic": deterministic,
                "semantic": semantic,
                "policy_replay": policy,
            },
        },
        "corrective_rag": {
            "evaluation_mode": "simulated_integration",
            "maximum_corrective_attempts": 1,
            "skip_generation_without_new_evidence": True,
            "artifact": corrective,
        },
        "live_runtime": {
            "initial_validation": live,
            "verified_instance_retest": targeted,
            "observations": [
                "FAST conversational bypass demonstrated.",
                "Supported factual answer with citations demonstrated.",
                "One supported answer manually checked against four factual claims.",
                "Bounded corrective retrieval demonstrated.",
                "Unsupported specialized retrieval capability blocked.",
                "Structural citation failure blocked before semantic verification.",
                "Low-confidence answers withheld.",
                "Verification reason exposed through API.",
                "V03 and V06 remained unanswered in verified-instance retest.",
            ],
        },
        "claim_verification": {
            "enabled_by_default": False,
            "status": "experimental_optional_capability",
            "default_call_budget": 5,
            "maximum_call_budget": 20,
            "complete_atomic_claim_coverage": False,
            "artifact": claims,
        },
        "frozen_configuration": {
            "retrieval": {
                "hybrid": True,
                "rrf": True,
                "rerank": True,
                "parent_expansion": True,
                "query_rewrite": False,
                "multi_query": False,
                "hyde": False,
                "rag_fusion": False,
            },
            "verification": {
                "minimum_confidence": 0.8,
                "minimum_conflict_confidence": 0.65,
                "answer_level_verification": True,
                "claim_level_verification_default": False,
                "fail_closed": True,
            },
            "corrective_retrieval": {
                "maximum_attempts": 1,
                "skip_without_new_evidence": True,
            },
            "security": {
                "tenant_scoped_evidence": True,
                "explicit_document_allowlist": True,
                "model_execution_authorization": True,
                "internal_external_processing_default": False,
            },
        },
        "excluded_from_effectiveness_metrics": [
            {
                "artifact": ("day4_evidence_jev_configuration_failure.json"),
                "reason": (
                    "Provider configuration failure; not a valid semantic effectiveness evaluation."
                ),
            },
            {
                "artifact": ("day4_targeted_retest.json"),
                "reason": ("Updated runtime instance was not confirmed."),
            },
        ],
        "limitations": [
            "Evidence ablation uses synthetic development cases.",
            "Risk-aware confidence policy was tuned and replayed on the same development dataset.",
            "Independent held-out validation is outstanding.",
            "Live validation is a small smoke test.",
            "Successful live corrective recovery is not established.",
            "No full live retrieval regression benchmark was repeated after Day 4 integration.",
            "Claim extraction groups citation-bearing statements "
            "and does not guarantee atomic claim completeness.",
            "Individual claim verification achieved 60 percent "
            "exact classification accuracy on five synthetic cases.",
            "Individual claim verification is not integrated "
            "into the default answer release pipeline.",
            "Provider confidence values are not calibrated probabilities of correctness.",
            "Provider costs in USD were not verified.",
            "End-to-end latency remains a performance concern.",
            "Some historical exported text contains encoding artifacts.",
            "Comprehensive adversarial and cross-tenant security validation remains outstanding.",
        ],
        "architecture_decisions": [
            "Retain answer-level semantic verification.",
            "Retain deterministic citation validation.",
            "Retain conservative confidence gating.",
            "Retain one bounded corrective retrieval attempt.",
            "Avoid redundant generation when no new evidence exists.",
            "Keep individual claim auditing optional.",
            "Do not introduce additional orchestration frameworks.",
            "Do not enable unproven retrieval techniques.",
            "Defer performance optimization to Day 6.",
            "Proceed to Temporal Retrieval, GraphRAG and SQL.",
        ],
    }

    OUTPUT.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=True,
        ),
        encoding="utf-8",
    )

    print("=" * 80)
    print("DAY 4 - EVIDENCE EVALUATION CONSOLIDATION")
    print("=" * 80)

    print("Reported tests passed: 358")
    print("Evidence benchmark: 30 cases")
    print("Baseline release accuracy: 26.67%")
    print("Semantic release accuracy: 100.00%")
    print("Risk-aware trust accuracy: 96.67%")
    print("Corrective simulation: 10/10")
    print("Claim classification accuracy: 60.00%")
    print("Claim verification default: Disabled")
    print("New external API calls: 0")

    print("\nSaved:", OUTPUT)


if __name__ == "__main__":
    main()
