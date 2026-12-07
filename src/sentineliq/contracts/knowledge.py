from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class KnowledgeStatus(str, Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    EXPIRED = "expired"
    REVOKED = "revoked"
    ARCHIVED = "archived"


class DataClassification(str, Enum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    HIGHLY_CONFIDENTIAL = "highly_confidential"


@dataclass(frozen=True, slots=True)
class KnowledgeSnapshot:
    snapshot_id: str | None = None
    as_of: datetime | None = None

    statuses: frozenset[KnowledgeStatus] = field(
        default_factory=lambda: frozenset({KnowledgeStatus.ACTIVE})
    )

    parser_version: str | None = None
    embedding_version: str | None = None

    period_start: datetime | None = None
    period_end: datetime | None = None

    version_numbers: frozenset[int] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        if not self.statuses:
            raise ValueError("knowledge snapshot requires at least one status")

        for timestamp in (
            self.period_start,
            self.period_end,
        ):
            if timestamp is not None:
                if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                    raise ValueError("Temporal timestamps must be timezone-aware")

        if (self.period_start is None) != (self.period_end is None):
            raise ValueError("Both temporal period boundaries are required")

        if (
            self.period_start is not None
            and self.period_end is not None
            and self.period_start >= self.period_end
        ):
            raise ValueError("Temporal period start must precede end")

        selectors = sum(
            (
                self.as_of is not None,
                self.period_start is not None,
                bool(self.version_numbers),
            )
        )

        if selectors > 1:
            raise ValueError("Temporal snapshot selectors are mutually exclusive")

        if any(
            isinstance(number, bool) or not isinstance(number, int) or number < 1
            for number in self.version_numbers
        ):
            raise ValueError("Version numbers must be positive integers")
