import re
from dataclasses import dataclass

CITATION_PATTERN = re.compile(r"\[(\d+)\]")

BRACKET_PATTERN = re.compile(r"\[([^\[\]\n]*)\]")

ABSTENTION_ANSWER = (
    "The available sources do not provide enough information to answer this question."
)


@dataclass(frozen=True, slots=True)
class CitationAssessment:
    valid_numbers: tuple[int, ...]
    invalid_numbers: tuple[int, ...]
    malformed_references: tuple[str, ...]

    missing_citations: bool
    is_abstention: bool

    passed: bool
    reason: str | None = None


class CitationValidator:
    def validate(
        self,
        *,
        answer: str,
        evidence_count: int,
    ) -> CitationAssessment:
        if evidence_count < 0:
            raise ValueError("evidence_count cannot be negative")

        numbers = {int(value) for value in CITATION_PATTERN.findall(answer)}

        valid_numbers = tuple(sorted(number for number in numbers if 1 <= number <= evidence_count))

        invalid_numbers = tuple(
            sorted(number for number in numbers if not 1 <= number <= evidence_count)
        )

        malformed = self._malformed_references(
            answer,
        )

        is_abstention = " ".join(answer.split()).casefold() == ABSTENTION_ANSWER.casefold()

        missing_citations = not numbers and not is_abstention

        reason = None

        if not answer.strip():
            reason = "empty_answer"

        elif malformed:
            reason = "malformed_citations"

        elif invalid_numbers:
            reason = "invalid_citation_numbers"

        elif is_abstention:
            reason = None

        elif evidence_count == 0:
            reason = "no_evidence"

        elif missing_citations:
            reason = "missing_citations"

        return CitationAssessment(
            valid_numbers=valid_numbers,
            invalid_numbers=invalid_numbers,
            malformed_references=malformed,
            missing_citations=missing_citations,
            is_abstention=is_abstention,
            passed=reason is None,
            reason=reason,
        )

    @staticmethod
    def _malformed_references(
        answer: str,
    ) -> tuple[str, ...]:
        malformed: list[str] = []

        for match in BRACKET_PATTERN.finditer(answer):
            value = match.group(1).strip()

            if not value:
                malformed.append(match.group(0))
                continue

            if re.fullmatch(r"\d+", match.group(1)):
                continue

            if re.match(r"^[+\-]?\d", value):
                malformed.append(match.group(0))

        return tuple(dict.fromkeys(malformed))
