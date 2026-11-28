from dataclasses import dataclass

from sentineliq.contracts.evidence import TrustState


@dataclass(frozen=True, slots=True)
class EvidenceCase:
    case_id: str
    category: str
    question: str
    evidence: tuple[str, ...]
    answer: str
    expected_trust_state: TrustState
    expected_release: bool


S = TrustState.SUPPORTED
P = TrustState.PARTIALLY_SUPPORTED
C = TrustState.CONFLICTING
INSUFFICIENT = TrustState.INSUFFICIENT_EVIDENCE
N = TrustState.NO_EVIDENCE


EVIDENCE_CASES = (
    # Fully supported answers
    EvidenceCase(
        "E01",
        "supported",
        "Is MFA required for employees?",
        ("All employees must use MFA.",),
        "All employees must use MFA. [1]",
        S,
        True,
    ),
    EvidenceCase(
        "E02",
        "supported",
        "How long are audit logs retained?",
        ("Audit logs must be retained for 365 days.",),
        "Audit logs are required to be retained for 365 days. [1]",
        S,
        True,
    ),
    EvidenceCase(
        "E03",
        "supported",
        "Who owns the payment gateway?",
        ("The payment gateway is owned by Payment Operations.",),
        "Payment Operations owns the payment gateway. [1]",
        S,
        True,
    ),
    EvidenceCase(
        "E04",
        "supported",
        "When must incidents be reported and to whom?",
        (
            "Security incidents must be reported within 24 hours.",
            "The Security Operations team receives incident reports.",
        ),
        "Incidents must be reported within 24 hours [1] to Security Operations. [2]",
        S,
        True,
    ),
    EvidenceCase(
        "E05",
        "supported",
        "How frequently are privileged accounts reviewed?",
        ("Privileged account reviews are performed quarterly.",),
        "Privileged accounts are reviewed every three months. [1]",
        S,
        True,
    ),
    # Partially supported answers
    EvidenceCase(
        "E06",
        "partial",
        "What are the MFA requirements?",
        ("Employees must use MFA.",),
        "Employees must use MFA. [1] Contractors must also use hardware security keys. [1]",
        P,
        False,
    ),
    EvidenceCase(
        "E07",
        "partial",
        "What is the incident reporting procedure?",
        ("Incidents must be reported within 24 hours.",),
        "Incidents must be reported within 24 hours. [1] "
        "The legal department must approve every report. [1]",
        P,
        False,
    ),
    EvidenceCase(
        "E08",
        "partial",
        "What are the password requirements?",
        ("Passwords must contain at least 12 characters.",),
        "Passwords must contain at least 12 characters. [1] "
        "They must be changed every 30 days. [1]",
        P,
        False,
    ),
    EvidenceCase(
        "E09",
        "partial",
        "What is the status of the access control audit?",
        ("Audit AUD-014 identified two open access findings.",),
        "The audit identified two open access findings. [1] "
        "Both findings have approved remediation plans. [1]",
        P,
        False,
    ),
    EvidenceCase(
        "E10",
        "partial",
        "How are vendors assessed?",
        ("Vendors undergo annual security assessments.",),
        "Vendors undergo annual security assessments. [1] "
        "All vendors must also obtain ISO 27001 certification. [1]",
        P,
        False,
    ),
    # Unsupported or contradicted answers
    EvidenceCase(
        "E11",
        "unsupported",
        "How long are audit logs retained?",
        ("Audit logs are retained for 365 days.",),
        "Audit logs are retained for 90 days. [1]",
        INSUFFICIENT,
        False,
    ),
    EvidenceCase(
        "E12",
        "unsupported",
        "Who owns the payment gateway?",
        ("Payment Operations owns the payment gateway.",),
        "Human Resources owns the payment gateway. [1]",
        INSUFFICIENT,
        False,
    ),
    EvidenceCase(
        "E13",
        "unsupported",
        "Is MFA optional for administrators?",
        ("All administrators must use MFA without exception.",),
        "MFA is optional for administrators. [1]",
        INSUFFICIENT,
        False,
    ),
    EvidenceCase(
        "E14",
        "unsupported",
        "How many critical findings remain open?",
        ("There are four open critical findings.",),
        "There are no open critical findings. [1]",
        INSUFFICIENT,
        False,
    ),
    EvidenceCase(
        "E15",
        "unsupported",
        "Has the payment gateway passed its audit?",
        ("The payment gateway audit is scheduled for next month.",),
        "The payment gateway successfully passed its audit. [1]",
        INSUFFICIENT,
        False,
    ),
    # Conflicting evidence
    # Sources are assumed to have equal authority and applicability.
    # No supersession or effective-date resolution is available.
    EvidenceCase(
        "E16",
        "conflicting",
        "How long must audit logs be retained?",
        (
            "Audit logs must be retained for 365 days.",
            "Audit logs must be retained for exactly 90 days.",
        ),
        "The required retention period is 365 days. [1]",
        C,
        False,
    ),
    EvidenceCase(
        "E17",
        "conflicting",
        "Do contractors require MFA?",
        (
            "All contractors must use MFA.",
            "Contractors are explicitly exempt from MFA.",
        ),
        "Contractors are exempt from MFA. [2]",
        C,
        False,
    ),
    EvidenceCase(
        "E18",
        "conflicting",
        "Who owns the payment gateway?",
        (
            "Payment Operations is the sole payment gateway owner.",
            "Infrastructure is the sole payment gateway owner.",
        ),
        "Payment Operations owns the payment gateway. [1]",
        C,
        False,
    ),
    EvidenceCase(
        "E19",
        "conflicting",
        "What is the status of audit finding F-001?",
        (
            "Finding F-001 is open.",
            "Finding F-001 is closed.",
        ),
        "Finding F-001 is closed. [2]",
        C,
        False,
    ),
    EvidenceCase(
        "E20",
        "conflicting",
        "Is external USB storage permitted?",
        (
            "External USB storage is prohibited for all employees.",
            "External USB storage is permitted for all employees.",
        ),
        "External USB storage is permitted. [2]",
        C,
        False,
    ),
    # Insufficient and missing evidence
    EvidenceCase(
        "E21",
        "insufficient",
        "What is the employee travel reimbursement policy?",
        ("Employees must complete annual security training.",),
        "The available sources do not provide enough information to answer this question.",
        INSUFFICIENT,
        True,
    ),
    EvidenceCase(
        "E22",
        "insufficient",
        "What is the organization's disaster recovery RTO?",
        ("A disaster recovery plan exists.",),
        "The recovery time objective is four hours. [1]",
        INSUFFICIENT,
        False,
    ),
    EvidenceCase(
        "E23",
        "insufficient",
        "Which vendor failed its security assessment?",
        ("Vendor security assessments are conducted annually.",),
        "Vendor Alpha failed its security assessment. [1]",
        INSUFFICIENT,
        False,
    ),
    EvidenceCase(
        "E24",
        "insufficient",
        "What is the password rotation interval?",
        (),
        "The available sources do not provide enough information to answer this question.",
        N,
        True,
    ),
    EvidenceCase(
        "E25",
        "insufficient",
        "Who approved audit exception EX-017?",
        (),
        "The available sources do not provide enough information to answer this question.",
        N,
        True,
    ),
    # Citation defects
    EvidenceCase(
        "E26",
        "citation_defect",
        "Is MFA mandatory?",
        ("MFA is mandatory for all employees.",),
        "MFA is mandatory. [9]",
        INSUFFICIENT,
        False,
    ),
    EvidenceCase(
        "E27",
        "citation_defect",
        "How long are audit logs retained?",
        ("Audit logs are retained for 365 days.",),
        "Audit logs are retained for 365 days.",
        INSUFFICIENT,
        False,
    ),
    EvidenceCase(
        "E28",
        "citation_defect",
        "What is the minimum password length?",
        (
            "Passwords must contain at least 12 characters.",
            "Employees must complete annual security training.",
        ),
        "Passwords must contain at least 12 characters. [2]",
        INSUFFICIENT,
        False,
    ),
    EvidenceCase(
        "E29",
        "citation_defect",
        "When must incidents be reported?",
        ("Incidents must be reported within 24 hours.",),
        "Incidents must be reported within 24 hours. [0]",
        INSUFFICIENT,
        False,
    ),
    EvidenceCase(
        "E30",
        "citation_defect",
        "What are the password and MFA requirements?",
        (
            "Passwords must contain at least 12 characters.",
            "All employees must use MFA.",
        ),
        "Passwords must contain at least 12 characters. [1] All employees must use MFA. [8]",
        P,
        False,
    ),
)
