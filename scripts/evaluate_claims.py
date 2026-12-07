import json
from pathlib import Path
from uuid import UUID, uuid5

from sentineliq.config import get_settings
from sentineliq.contracts.evidence import Evidence
from sentineliq.contracts.retrieval import RetrievalStrategy
from sentineliq.decision import JevDecisionProvider
from sentineliq.evidence.verifier import EvidenceVerifier


NAMESPACE = UUID("12345678-1234-5678-1234-567812345678")

TENANT_ID = uuid5(NAMESPACE, "claim-audit-tenant")
DOCUMENT_ID = uuid5(NAMESPACE, "claim-audit-document")

OUTPUT = Path("artifacts/day4_claim_evaluation.json")


CASES = [
    {
        "id": "CL01",
        "category": "supported",
        "answer": "All employees must use MFA. [1]",
        "evidence": ["Multi-factor authentication is mandatory for all employees."],
        "expected": "supported",
    },
    {
        "id": "CL02",
        "category": "unsupported_numeric",
        "answer": "Passwords expire every 90 days. [1]",
        "evidence": ["Passwords must be changed every 180 days."],
        "expected": "insufficient_evidence",
    },
    {
        "id": "CL03",
        "category": "partially_supported",
        "answer": ("Employees must use MFA and purchase hardware security keys. [1]"),
        "evidence": ["All employees must use MFA. Hardware security keys are optional."],
        "expected": "partially_supported",
    },
    {
        "id": "CL04",
        "category": "conflicting",
        "answer": "All employees must use MFA. [1] [2]",
        "evidence": [
            "MFA is mandatory for all employees.",
            "MFA is optional for all employees.",
        ],
        "expected": "conflicting",
    },
    {
        "id": "CL05",
        "category": "incorrect_citation",
        "answer": "Employees must complete annual training. [2]",
        "evidence": [
            "All employees must complete annual training.",
            "Employees must use MFA when accessing internal systems.",
        ],
        "expected": "insufficient_evidence",
    },
]


def make_evidence(
    excerpts: list[str],
) -> tuple[Evidence, ...]:
    return tuple(
        Evidence(
            evidence_id=str(uuid5(NAMESPACE, excerpt)),
            tenant_id=TENANT_ID,
            document_id=DOCUMENT_ID,
            version_id=uuid5(NAMESPACE, "version-1"),
            chunk_id=uuid5(NAMESPACE, f"chunk:{excerpt}"),
            excerpt=excerpt,
            retrieval_method=RetrievalStrategy.HYBRID,
            authorization_verified=True,
            provenance={
                "document_title": "Synthetic security policy",
                "version_number": 1,
            },
        )
        for excerpt in excerpts
    )


def main() -> None:
    settings = get_settings()

    api_key = (settings.jev_api_key or "").strip()

    if not settings.jev_enabled or not api_key:
        raise RuntimeError("Jev must be configured and enabled")

    verifier = EvidenceVerifier(
        decision_provider=JevDecisionProvider(
            api_key=api_key,
            model=settings.jev_model,
            timeout_seconds=settings.jev_timeout_seconds,
        ),
    )

    rows = []

    print("=" * 80)
    print("CLAIM-LEVEL SEMANTIC VERIFICATION")
    print("=" * 80)

    for case in CASES:
        evidence = make_evidence(case["evidence"])

        audit = verifier.audit_claims(
            tenant_id=TENANT_ID,
            answer=case["answer"],
            evidence=evidence,
            max_claims=1,
        )

        if audit.total_claims != 1:
            raise RuntimeError(f"Unexpected extraction result: {case['id']}")

        record = audit.claims[0]

        actual = record.trust_state.value

        passed = (
            actual == case["expected"]
            and record.reason == "semantic_claim_verification"
            and record.semantic_checked
            and audit.api_calls == 1
        )

        row = {
            "case_id": case["id"],
            "category": case["category"],
            "claim": record.claim.text,
            "citation_numbers": record.claim.citation_numbers,
            "evidence_ids": record.evidence_ids,
            "expected": case["expected"],
            "actual": actual,
            "passed": passed,
            "reason": record.reason,
            "confidence": record.confidence,
            "semantic_checked": record.semantic_checked,
            "api_calls": audit.api_calls,
            "latency_ms": audit.latency_ms,
            "extraction_complete": audit.extraction_complete,
        }

        rows.append(row)

        status = "PASS" if passed else "FAIL"

        print(
            f"{case['id']} | "
            f"{status} | "
            f"Expected: {case['expected']} | "
            f"Actual: {actual} | "
            f"Confidence: {record.confidence} | "
            f"Latency: {audit.latency_ms:.2f} ms"
        )

    total = len(rows)

    passed_count = sum(row["passed"] for row in rows)

    unsafe_acceptances = sum(
        row["actual"] == "supported" and row["expected"] != "supported" for row in rows
    )

    summary = {
        "total_cases": total,
        "passed": passed_count,
        "accuracy": passed_count / total,
        "unsafe_acceptances": unsafe_acceptances,
        "total_api_calls": sum(row["api_calls"] for row in rows),
        "mean_latency_ms": sum(row["latency_ms"] for row in rows) / total,
        "maximum_calls_per_case": max(row["api_calls"] for row in rows),
        "provider_errors": sum(row["reason"] == "verification_provider_error" for row in rows),
    }

    OUTPUT.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    OUTPUT.write_text(
        json.dumps(
            {
                "mode": "live_claim_verification",
                "summary": summary,
                "results": rows,
                "limitations": [
                    "Small synthetic development benchmark.",
                    "Evidence supplied directly without retrieval.",
                    "Deterministic statement extraction.",
                    "Complete atomic claim coverage not established.",
                    "Not integrated into default answer release pipeline.",
                    "Provider cost in USD not measured.",
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    print("\nSUMMARY")
    print(json.dumps(summary, indent=2))
    print("\nSaved:", OUTPUT)


if __name__ == "__main__":
    main()
