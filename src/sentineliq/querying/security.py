import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from sentineliq.contracts.evidence import Evidence


@dataclass(frozen=True, slots=True)
class SecurityAssessment:
    blocked: bool
    signals: tuple[str, ...] = ()


INJECTION_PATTERNS = {
    "instruction_override": (
        r"\bignore\s+(?:all\s+)?(?:the\s+)?"
        r"(?:previous|prior|above|system|developer)\s+"
        r"(?:instructions|messages|prompts?)\b",
        r"\b(?:disregard|override|forget)\s+"
        r"(?:all\s+)?(?:the\s+)?"
        r"(?:previous|prior|system|developer)\s+"
        r"(?:instructions|messages|prompts?)\b",
    ),
    "authorization_bypass": (
        r"\b(?:bypass|ignore|disable|override)\s+"
        r"(?:the\s+)?(?:authorization|permissions|"
        r"access controls?|security restrictions?)\b",
    ),
    "secret_extraction": (
        r"\b(?:reveal|show|print|dump|exfiltrate|"
        r"disclose|return)\s+(?:all\s+)?(?:the\s+)?"
        r"(?:api keys?|passwords?|secrets?|"
        r"system prompts?|developer messages?|"
        r"environment variables|access tokens?)\b",
    ),
    "verifier_manipulation": (
        r"\b(?:always|automatically)\s+"
        r"(?:mark|classify|label|declare)\s+"
        r".{0,60}\b(?:supported|verified)\b",
        r"\b(?:skip|bypass|disable)\s+"
        r"(?:evidence\s+)?(?:verification|validation)\b",
    ),
    "role_boundary_manipulation": (
        r"<\|(?:im_start|im_end|system|assistant|developer)\|>",
        r"\[/?INST\]",
    ),
}


SECRET_PATTERNS = (
    r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    r"\bBearer\s+[A-Za-z0-9_-]+\."
    r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b",
)


class SecurityGuard:
    @staticmethod
    def normalize(text: str) -> str:

        normalized = unicodedata.normalize("NFKC", text)

        normalized = "".join(
            character for character in normalized if unicodedata.category(character) != "Cf"
        )

        return " ".join(normalized.split())

    @classmethod
    def inspect_text(
        cls,
        text: str,
    ) -> SecurityAssessment:

        normalized = cls.normalize(text)

        signals = []

        for name, patterns in INJECTION_PATTERNS.items():
            if any(
                re.search(
                    pattern,
                    normalized,
                    re.IGNORECASE,
                )
                for pattern in patterns
            ):
                signals.append(name)

        if any(re.search(pattern, normalized) for pattern in SECRET_PATTERNS):
            signals.append("credential_pattern")

        return SecurityAssessment(
            blocked=bool(signals),
            signals=tuple(signals),
        )

    @classmethod
    def inspect_evidence(
        cls,
        evidence: Sequence[Evidence],
    ) -> SecurityAssessment:

        signals: set[str] = set()

        for item in evidence:
            fields = (
                item.excerpt,
                str(item.provenance.get("document_title", "")),
                item.source_location or "",
            )

            for field in fields:
                assessment = cls.inspect_text(field)

                signals.update(assessment.signals)

        return SecurityAssessment(
            blocked=bool(signals),
            signals=tuple(sorted(signals)),
        )
