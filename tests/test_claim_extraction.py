import pytest

from sentineliq.contracts.evidence import Claim
from sentineliq.evidence.citations import (
    ABSTENTION_ANSWER,
    ClaimExtractor,
)


def test_extract_single_claim():
    claims = ClaimExtractor().extract("MFA is mandatory. [1]")

    assert len(claims) == 1
    assert claims[0].claim_id == 1
    assert claims[0].text == "MFA is mandatory"
    assert claims[0].citation_numbers == (1,)


def test_extract_multiple_claims():
    claims = ClaimExtractor().extract("MFA is mandatory. [1] Passwords expire after 90 days. [2]")

    assert len(claims) == 2

    assert claims[0].citation_numbers == (1,)
    assert claims[1].citation_numbers == (2,)

    assert claims[0].claim_id == 1
    assert claims[1].claim_id == 2


def test_extract_multiple_citations():
    claims = ClaimExtractor().extract("MFA applies to all employees. [1] [2]")

    assert len(claims) == 1

    assert claims[0].citation_numbers == (
        1,
        2,
    )


def test_duplicate_citations_are_deduplicated():
    claims = ClaimExtractor().extract("MFA is mandatory. [1] [1]")

    assert len(claims) == 1

    assert claims[0].citation_numbers == (1,)


def test_uncited_trailing_content_is_preserved():
    claims = ClaimExtractor().extract(
        "MFA is mandatory. [1] Employees must purchase hardware keys."
    )

    assert len(claims) == 2

    assert claims[0].citation_numbers == (1,)
    assert claims[1].citation_numbers == ()

    assert claims[1].text == ("Employees must purchase hardware keys")


def test_uncited_answer_is_preserved():
    claims = ClaimExtractor().extract("MFA is mandatory.")

    assert len(claims) == 1
    assert claims[0].citation_numbers == ()


def test_abstention_has_no_claims():
    claims = ClaimExtractor().extract(ABSTENTION_ANSWER)

    assert claims == ()


def test_empty_answer_has_no_claims():
    claims = ClaimExtractor().extract("")

    assert claims == ()


def test_markdown_bullets():
    claims = ClaimExtractor().extract("- MFA is mandatory. [1]\n- Annual training is required. [2]")

    assert len(claims) == 2

    assert claims[0].text == ("MFA is mandatory")

    assert claims[1].text == ("Annual training is required")


def test_invalid_citation_number():
    with pytest.raises(ValueError):
        ClaimExtractor().extract("MFA is mandatory. [0]")


def test_claim_rejects_empty_text():
    with pytest.raises(ValueError):
        Claim(
            claim_id=1,
            text=" ",
            citation_numbers=(1,),
        )


def test_claim_rejects_invalid_id():
    with pytest.raises(ValueError):
        Claim(
            claim_id=0,
            text="MFA is mandatory",
            citation_numbers=(1,),
        )


def test_claim_rejects_duplicate_citations():
    with pytest.raises(ValueError):
        Claim(
            claim_id=1,
            text="MFA is mandatory",
            citation_numbers=(1, 1),
        )
