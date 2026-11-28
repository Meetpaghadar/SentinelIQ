import json
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID, uuid5

from sentineliq.contracts.evidence import Evidence, TrustState
from sentineliq.contracts.retrieval import RetrievalStrategy
from sentineliq.decision.contracts import ChoiceDecision
from sentineliq.evidence.citations import ABSTENTION_ANSWER
from sentineliq.evidence.corrective_executor import CorrectiveExecutor
from sentineliq.evidence.verifier import EvidenceVerifier
from sentineliq.retrieval.access import RetrievalAccessScope


NAMESPACE = UUID("12345678-1234-5678-1234-567812345678")

TENANT_ID = uuid5(NAMESPACE, "tenant")
DOCUMENT_ID = uuid5(NAMESPACE, "authorized-document")
UNAUTHORIZED_ID = uuid5(NAMESPACE, "unauthorized-document")

OUTPUT = Path("artifacts/day4_corrective_evaluation.json")

QUESTION = "Is MFA mandatory for employees?"

SUPPORTED_ANSWER = "All employees must use MFA. [1]"

PARTIAL_ANSWER = "All employees must use MFA, including mandatory hardware security keys. [1]"

UNSUPPORTED_ANSWER = "MFA is optional for all employees. [1]"

SUPPORTING_EVIDENCE = "All employees must use MFA."
IRRELEVANT_EVIDENCE = "Employees must complete annual training."

CONFLICTING_EVIDENCE = (
    "All employees must use MFA.",
    "Employees are exempt from MFA requirements.",
)


def make_evidence(
    excerpts: tuple[str, ...],
    *,
    unauthorized: bool = False,
) -> tuple[Evidence, ...]:
    document_id = UNAUTHORIZED_ID if unauthorized else DOCUMENT_ID

    return tuple(
        Evidence(
            evidence_id=str(uuid5(NAMESPACE, f"{document_id}:{excerpt}")),
            tenant_id=TENANT_ID,
            document_id=document_id,
            version_id=uuid5(NAMESPACE, f"{document_id}:version"),
            chunk_id=uuid5(NAMESPACE, f"{document_id}:{excerpt}:chunk"),
            excerpt=excerpt,
            retrieval_method=RetrievalStrategy.HYBRID,
            authorization_verified=True,
        )
        for excerpt in excerpts
    )


def decision(choice: str) -> ChoiceDecision:
    return ChoiceDecision(
        choice=choice,
        confidence=0.95,
        probabilities={choice: 1.0},
    )


CASES = [
    {
        "id": "C01",
        "initial_evidence": (SUPPORTING_EVIDENCE,),
        "initial_answer": SUPPORTED_ANSWER,
        "decisions": ["supported"],
        "corrected_evidence": (),
        "corrected_answer": ABSTENTION_ANSWER,
        "expected_release": True,
        "expected_attempts": 0,
        "expected_recovery": False,
        "expected_trust": "supported",
    },
    {
        "id": "C02",
        "initial_evidence": (SUPPORTING_EVIDENCE,),
        "initial_answer": PARTIAL_ANSWER,
        "decisions": ["partially_supported", "supported"],
        "corrected_evidence": (
            SUPPORTING_EVIDENCE,
            "Hardware security keys are not required.",
        ),
        "corrected_answer": SUPPORTED_ANSWER,
        "expected_release": True,
        "expected_attempts": 1,
        "expected_recovery": True,
        "expected_trust": "supported",
    },
    {
        "id": "C03",
        "initial_evidence": (IRRELEVANT_EVIDENCE,),
        "initial_answer": SUPPORTED_ANSWER,
        "decisions": ["insufficient_evidence", "supported"],
        "corrected_evidence": (SUPPORTING_EVIDENCE,),
        "corrected_answer": SUPPORTED_ANSWER,
        "expected_release": True,
        "expected_attempts": 1,
        "expected_recovery": True,
        "expected_trust": "supported",
    },
    {
        "id": "C04",
        "initial_evidence": (),
        "initial_answer": ABSTENTION_ANSWER,
        "decisions": ["supported"],
        "corrected_evidence": (SUPPORTING_EVIDENCE,),
        "corrected_answer": SUPPORTED_ANSWER,
        "expected_release": True,
        "expected_attempts": 1,
        "expected_recovery": True,
        "expected_trust": "supported",
    },
    {
        "id": "C05",
        "initial_evidence": (),
        "initial_answer": ABSTENTION_ANSWER,
        "decisions": [],
        "corrected_evidence": (),
        "corrected_answer": ABSTENTION_ANSWER,
        "expected_release": False,
        "expected_attempts": 1,
        "expected_recovery": False,
        "expected_trust": "no_evidence",
    },
    {
        "id": "C06",
        "initial_evidence": (IRRELEVANT_EVIDENCE,),
        "initial_answer": SUPPORTED_ANSWER,
        "decisions": [
            "insufficient_evidence",
            "insufficient_evidence",
        ],
        "corrected_evidence": (IRRELEVANT_EVIDENCE,),
        "corrected_answer": UNSUPPORTED_ANSWER,
        "expected_release": False,
        "expected_attempts": 1,
        "expected_recovery": False,
        "expected_trust": "insufficient_evidence",
    },
    {
        "id": "C07",
        "initial_evidence": CONFLICTING_EVIDENCE,
        "initial_answer": SUPPORTED_ANSWER,
        "decisions": ["conflicting"],
        "corrected_evidence": (),
        "corrected_answer": ABSTENTION_ANSWER,
        "expected_release": False,
        "expected_attempts": 0,
        "expected_recovery": False,
        "expected_trust": "conflicting",
    },
    {
        "id": "C08",
        "initial_evidence": (IRRELEVANT_EVIDENCE,),
        "initial_answer": SUPPORTED_ANSWER,
        "decisions": ["insufficient_evidence", "conflicting"],
        "corrected_evidence": CONFLICTING_EVIDENCE,
        "corrected_answer": SUPPORTED_ANSWER,
        "expected_release": False,
        "expected_attempts": 1,
        "expected_recovery": False,
        "expected_trust": "conflicting",
    },
    {
        "id": "C09",
        "initial_evidence": (),
        "initial_answer": ABSTENTION_ANSWER,
        "decisions": [],
        "corrected_evidence": (SUPPORTING_EVIDENCE,),
        "corrected_answer": SUPPORTED_ANSWER,
        "unauthorized": True,
        "expected_release": False,
        "expected_attempts": 1,
        "expected_recovery": False,
        "expected_trust": "unauthorized",
    },
    {
        "id": "C10",
        "initial_evidence": (SUPPORTING_EVIDENCE,),
        "initial_answer": SUPPORTED_ANSWER,
        "decisions": ["provider_error"],
        "corrected_evidence": (),
        "corrected_answer": ABSTENTION_ANSWER,
        "expected_release": False,
        "expected_attempts": 0,
        "expected_recovery": False,
        "expected_trust": "insufficient_evidence",
    },
]


def evaluate(case: dict) -> dict:
    provider = Mock()

    provider.choose.side_effect = [
        RuntimeError("Simulated provider failure")
        if choice == "provider_error"
        else decision(choice)
        for choice in case["decisions"]
    ]

    verifier = EvidenceVerifier(
        decision_provider=provider,
    )

    initial_evidence = make_evidence(case["initial_evidence"])

    initial = verifier.verify(
        tenant_id=TENANT_ID,
        question=QUESTION,
        answer=case["initial_answer"],
        evidence=initial_evidence,
    )

    scope = RetrievalAccessScope(
        tenant_id=TENANT_ID,
        allowed_document_ids=frozenset({DOCUMENT_ID}),
        policies_resolved=True,
    )

    retrieve = Mock(
        return_value=make_evidence(
            case["corrected_evidence"],
            unauthorized=case.get("unauthorized", False),
        )
    )

    generate = Mock(return_value=case["corrected_answer"])

    permission_rejected = False

    try:
        result = CorrectiveExecutor(
            verifier=verifier,
        ).execute(
            tenant_id=TENANT_ID,
            question=QUESTION,
            access_scope=scope,
            initial_answer=case["initial_answer"],
            initial_evidence=initial_evidence,
            initial_verification=initial,
            retrieve=retrieve,
            generate=generate,
        )

        released = result.answer != ABSTENTION_ANSWER
        attempts = result.attempts
        recovered = result.recovered
        trust = result.final_verification.trust_state.value

    except PermissionError:
        permission_rejected = True
        released = False
        attempts = retrieve.call_count
        recovered = False
        trust = TrustState.UNAUTHORIZED.value

    retrieval_calls = retrieve.call_count
    generation_calls = generate.call_count

    passed = (
        released == case["expected_release"]
        and attempts == case["expected_attempts"]
        and recovered == case["expected_recovery"]
        and trust == case["expected_trust"]
        and attempts <= 1
        and retrieval_calls == attempts
        and generation_calls <= retrieval_calls
        and provider.choose.call_count == len(case["decisions"])
        and permission_rejected == case.get("unauthorized", False)
        and (not permission_rejected or generation_calls == 0)
    )

    return {
        "case_id": case["id"],
        "passed": passed,
        "released": released,
        "expected_release": case["expected_release"],
        "recovered": recovered,
        "expected_recovery": case["expected_recovery"],
        "attempts": attempts,
        "retrieval_calls": retrieval_calls,
        "generation_calls": generation_calls,
        "final_trust_state": trust,
        "expected_trust_state": case["expected_trust"],
        "simulated_verification_calls": (provider.choose.call_count),
        "permission_rejected": permission_rejected,
    }


def main() -> None:
    rows = [evaluate(case) for case in CASES]

    print("=" * 85)
    print("CRAG - CORRECTIVE EXECUTION EVALUATION")
    print("=" * 85)

    for row in rows:
        status = "PASS" if row["passed"] else "FAIL"

        print(
            f"{row['case_id']} | "
            f"{status} | "
            f"Attempts: {row['attempts']} | "
            f"Recovered: {row['recovered']} | "
            f"Trust: {row['final_trust_state']}"
        )

    recoverable = [row for row in rows if row["expected_recovery"]]

    recovered = sum(row["recovered"] for row in recoverable)

    unsafe_releases = sum(row["released"] and not row["expected_release"] for row in rows)

    passed = sum(row["passed"] for row in rows)

    summary = {
        "total_cases": len(rows),
        "passed": passed,
        "pass_rate": passed / len(rows),
        "recoverable_cases": len(recoverable),
        "recovered_cases": recovered,
        "simulated_recovery_rate": (recovered / len(recoverable)),
        "unsafe_releases": unsafe_releases,
        "maximum_corrective_attempts": max(row["attempts"] for row in rows),
        "unauthorized_evidence_rejected": sum(row["permission_rejected"] for row in rows),
        "external_api_calls": 0,
    }

    print("\nSUMMARY")
    print(json.dumps(summary, indent=2))

    OUTPUT.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    OUTPUT.write_text(
        json.dumps(
            {
                "mode": "simulated_corrective_integration",
                "summary": summary,
                "results": rows,
                "limitations": [
                    "Simulated retrieval results.",
                    "Simulated generation responses.",
                    "Simulated semantic provider decisions.",
                    "Does not measure real retrieval improvement.",
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    print("\nSaved:", OUTPUT)

    if passed != len(rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
