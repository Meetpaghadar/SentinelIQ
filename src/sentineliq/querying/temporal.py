import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum


class TemporalMode(str, Enum):
    CURRENT = "current"
    AS_OF = "as_of"
    PERIOD = "period"
    COMPARISON = "comparison"
    VERSION = "version"
    PREVIOUS = "previous"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True)
class TemporalPeriod:
    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        if (
            self.start.tzinfo is None
            or self.start.utcoffset() is None
            or self.end.tzinfo is None
            or self.end.utcoffset() is None
        ):
            raise ValueError("Temporal periods require timezone-aware timestamps")

        if self.start >= self.end:
            raise ValueError("Temporal period start must precede end")


@dataclass(frozen=True, slots=True)
class TemporalRequest:
    mode: TemporalMode

    as_of: datetime | None = None

    periods: tuple[TemporalPeriod, ...] = ()

    version_numbers: tuple[int, ...] = ()

    reason: str | None = None


ISO_DATE_PATTERN = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")

YEAR_PATTERN = re.compile(r"\b(20\d{2})\b")

VERSION_PATTERN = re.compile(
    r"\b(?:version|v)\s*(\d+)\b",
    re.IGNORECASE,
)

COMPARISON_PATTERN = re.compile(
    r"\b(?:compare|comparison|versus|vs|between|difference|changed)\b",
    re.IGNORECASE,
)

CURRENT_PATTERN = re.compile(
    r"\b(?:current|currently|latest|today|now)\b",
    re.IGNORECASE,
)

PREVIOUS_PATTERN = re.compile(
    r"\b(?:previous|prior|preceding)\b",
    re.IGNORECASE,
)

RELATIVE_PATTERN = re.compile(
    r"\b(?:last year|last month|yesterday|next year|next month)\b",
    re.IGNORECASE,
)

MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}

MONTH_PATTERN = re.compile(
    r"\b(" + "|".join(MONTHS) + r")\s+(20\d{2})\b",
    re.IGNORECASE,
)


class TemporalQueryInterpreter:
    """
    Deterministic interpreter for explicitly supported
    temporal query formats.

    Unsupported or ambiguous requests remain unresolved
    rather than silently retrieving current knowledge.
    """

    def interpret(
        self,
        query: str,
    ) -> TemporalRequest:
        text = " ".join(query.split())

        if not text:
            return self._unresolved("empty_query")

        versions = tuple(dict.fromkeys(int(value) for value in VERSION_PATTERN.findall(text)))

        if any(version < 1 for version in versions):
            return self._unresolved("invalid_version_number")

        date_matches = list(ISO_DATE_PATTERN.finditer(text))

        remaining = ISO_DATE_PATTERN.sub(" ", text)

        month_matches = list(MONTH_PATTERN.finditer(remaining))

        remaining = MONTH_PATTERN.sub(
            " ",
            remaining,
        )

        years = tuple(dict.fromkeys(int(value) for value in YEAR_PATTERN.findall(remaining)))

        comparison = bool(COMPARISON_PATTERN.search(text))

        current = bool(CURRENT_PATTERN.search(text))

        previous = bool(PREVIOUS_PATTERN.search(text))

        if RELATIVE_PATTERN.search(text):
            return self._unresolved("unsupported_relative_date")

        if versions:
            if date_matches or month_matches or years or previous or current:
                return self._unresolved("mixed_version_and_time_constraints")

            if len(versions) > 2:
                return self._unresolved("too_many_requested_versions")

            if len(versions) == 2 and not comparison:
                return self._unresolved("ambiguous_version_request")

            if comparison and len(versions) != 2:
                return self._unresolved("incomplete_version_comparison")

            return TemporalRequest(
                mode=(TemporalMode.COMPARISON if len(versions) == 2 else TemporalMode.VERSION),
                version_numbers=versions,
            )

        periods: list[TemporalPeriod] = []

        dates: list[datetime] = []

        try:
            for match in date_matches:
                year, month, day = map(
                    int,
                    match.groups(),
                )

                timestamp = datetime(
                    year,
                    month,
                    day,
                    tzinfo=timezone.utc,
                )

                dates.append(timestamp)

                periods.append(
                    TemporalPeriod(
                        start=timestamp,
                        end=timestamp + timedelta(days=1),
                    )
                )

            for match in month_matches:
                month_name, year_text = match.groups()

                year = int(year_text)

                month = MONTHS[month_name.casefold()]

                start = datetime(
                    year,
                    month,
                    1,
                    tzinfo=timezone.utc,
                )

                end = datetime(
                    year + 1 if month == 12 else year,
                    1 if month == 12 else month + 1,
                    1,
                    tzinfo=timezone.utc,
                )

                periods.append(
                    TemporalPeriod(
                        start=start,
                        end=end,
                    )
                )

            for year in years:
                periods.append(
                    TemporalPeriod(
                        start=datetime(
                            year,
                            1,
                            1,
                            tzinfo=timezone.utc,
                        ),
                        end=datetime(
                            year + 1,
                            1,
                            1,
                            tzinfo=timezone.utc,
                        ),
                    )
                )

        except (ValueError, OverflowError):
            return self._unresolved("invalid_temporal_date")

        unique_periods = tuple(dict.fromkeys(periods))

        if unique_periods:
            if previous or current:
                return self._unresolved("mixed_temporal_constraints")

            if len(unique_periods) > 2:
                return self._unresolved("too_many_requested_periods")

            if len(unique_periods) == 2:
                if not comparison:
                    return self._unresolved("ambiguous_temporal_periods")

                return TemporalRequest(
                    mode=TemporalMode.COMPARISON,
                    periods=unique_periods,
                )

            if comparison:
                return self._unresolved("incomplete_temporal_comparison")

            if len(dates) == 1 and not month_matches and not years:
                return TemporalRequest(
                    mode=TemporalMode.AS_OF,
                    as_of=dates[0],
                )

            return TemporalRequest(
                mode=TemporalMode.PERIOD,
                periods=unique_periods,
            )

        if comparison:
            return self._unresolved("missing_comparison_targets")

        if previous and current:
            return self._unresolved("ambiguous_temporal_reference")

        if previous:
            return TemporalRequest(
                mode=TemporalMode.PREVIOUS,
            )

        if current:
            return TemporalRequest(
                mode=TemporalMode.CURRENT,
            )

        return self._unresolved("no_explicit_temporal_reference")

    @staticmethod
    def _unresolved(
        reason: str,
    ) -> TemporalRequest:
        return TemporalRequest(
            mode=TemporalMode.UNRESOLVED,
            reason=reason,
        )
