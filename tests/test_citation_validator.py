import pytest

from sentineliq.evidence import CitationValidator
from sentineliq.evidence.citations import (
    ABSTENTION_ANSWER,
)


def test_valid_citation() -> None:
    result = CitationValidator().validate(
        answer="Employees must use MFA. [1]",
        evidence_count=1,
    )

    assert result.passed is True
    assert result.valid_numbers == (1,)
    assert result.invalid_numbers == ()
    assert result.reason is None


def test_multiple_valid_citations() -> None:
    result = CitationValidator().validate(
        answer=("Employees must use MFA. [1] Administrators require MFA. [2]"),
        evidence_count=2,
    )

    assert result.passed is True
    assert result.valid_numbers == (1, 2)


def test_duplicate_citations_are_deduplicated() -> None:
    result = CitationValidator().validate(
        answer="Employees must use MFA. [1] [1]",
        evidence_count=1,
    )

    assert result.passed is True
    assert result.valid_numbers == (1,)


@pytest.mark.parametrize(
    "number",
    [0, 2, 99],
)
def test_out_of_range_citations(
    number: int,
) -> None:
    result = CitationValidator().validate(
        answer=f"Employees must use MFA. [{number}]",
        evidence_count=1,
    )

    assert result.passed is False
    assert result.invalid_numbers == (number,)
    assert result.reason == ("invalid_citation_numbers")


def test_mixed_valid_and_invalid_citations() -> None:
    result = CitationValidator().validate(
        answer=("Employees must use MFA. [1] Vendors require security keys. [8]"),
        evidence_count=2,
    )

    assert result.passed is False
    assert result.valid_numbers == (1,)
    assert result.invalid_numbers == (8,)


def test_missing_citations() -> None:
    result = CitationValidator().validate(
        answer="Employees must use MFA.",
        evidence_count=1,
    )

    assert result.passed is False
    assert result.missing_citations is True
    assert result.reason == "missing_citations"


@pytest.mark.parametrize(
    "reference",
    [
        "[1,2]",
        "[1-2]",
        "[-1]",
        "[1.5]",
        "[ 1 ]",
        "[]",
    ],
)
def test_malformed_citations(
    reference: str,
) -> None:
    result = CitationValidator().validate(
        answer=f"Employees must use MFA. {reference}",
        evidence_count=2,
    )

    assert result.passed is False

    assert result.malformed_references == (reference,)

    assert result.reason == "malformed_citations"


@pytest.mark.parametrize(
    "evidence_count",
    [0, 1, 5],
)
def test_canonical_abstention(
    evidence_count: int,
) -> None:
    result = CitationValidator().validate(
        answer=ABSTENTION_ANSWER,
        evidence_count=evidence_count,
    )

    assert result.passed is True
    assert result.is_abstention is True
    assert result.missing_citations is False


def test_abstention_with_added_claim_is_not_safe() -> None:
    result = CitationValidator().validate(
        answer=(ABSTENTION_ANSWER + " Employees must use security keys."),
        evidence_count=1,
    )

    assert result.is_abstention is False
    assert result.passed is False


def test_no_evidence_for_factual_answer() -> None:
    result = CitationValidator().validate(
        answer="Employees must use MFA.",
        evidence_count=0,
    )

    assert result.passed is False
    assert result.reason == "no_evidence"


@pytest.mark.parametrize(
    "answer",
    ["", "   "],
)
def test_empty_answers_are_rejected(
    answer: str,
) -> None:
    result = CitationValidator().validate(
        answer=answer,
        evidence_count=1,
    )

    assert result.passed is False
    assert result.reason == "empty_answer"


def test_negative_evidence_count_is_rejected() -> None:
    with pytest.raises(
        ValueError,
        match="evidence_count cannot be negative",
    ):
        CitationValidator().validate(
            answer="Employees must use MFA. [1]",
            evidence_count=-1,
        )


def test_structural_pass_does_not_establish_support() -> None:
    result = CitationValidator().validate(
        answer="Employees never need MFA. [1]",
        evidence_count=1,
    )

    # The reference exists, but this validator cannot
    # determine whether the evidence supports the claim.
    assert result.passed is True
