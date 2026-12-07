from datetime import datetime, timezone

import pytest

from sentineliq.querying.temporal import (
    TemporalMode,
    TemporalQueryInterpreter,
)


def utc(
    year: int,
    month: int = 1,
    day: int = 1,
) -> datetime:
    return datetime(
        year,
        month,
        day,
        tzinfo=timezone.utc,
    )


def test_current_policy():
    request = TemporalQueryInterpreter().interpret("What is the current MFA policy?")

    assert request.mode is TemporalMode.CURRENT


def test_latest_policy():
    request = TemporalQueryInterpreter().interpret("Show the latest security policy")

    assert request.mode is TemporalMode.CURRENT


def test_exact_historical_date():
    request = TemporalQueryInterpreter().interpret("What was the policy on 2024-06-01?")

    assert request.mode is TemporalMode.AS_OF

    assert request.as_of == utc(2024, 6, 1)


def test_historical_year():
    request = TemporalQueryInterpreter().interpret("What was the MFA policy in 2024?")

    assert request.mode is TemporalMode.PERIOD

    assert len(request.periods) == 1

    assert request.periods[0].start == utc(2024)

    assert request.periods[0].end == utc(2025)


def test_historical_month():
    request = TemporalQueryInterpreter().interpret("What was the policy in June 2024?")

    assert request.mode is TemporalMode.PERIOD

    assert request.periods[0].start == utc(2024, 6)

    assert request.periods[0].end == utc(2024, 7)


def test_december_rollover():
    request = TemporalQueryInterpreter().interpret("What was the policy in December 2024?")

    assert request.periods[0].start == utc(2024, 12)

    assert request.periods[0].end == utc(2025)


def test_year_comparison():
    request = TemporalQueryInterpreter().interpret("Compare the MFA policy in 2024 and 2026")

    assert request.mode is TemporalMode.COMPARISON

    assert len(request.periods) == 2

    assert request.periods[0].start == utc(2024)

    assert request.periods[1].start == utc(2026)


def test_exact_date_comparison():
    request = TemporalQueryInterpreter().interpret("Compare policy on 2024-01-01 versus 2026-01-01")

    assert request.mode is TemporalMode.COMPARISON

    assert len(request.periods) == 2


def test_version_request():
    request = TemporalQueryInterpreter().interpret("Show version 2 of the security policy")

    assert request.mode is TemporalMode.VERSION

    assert request.version_numbers == (2,)


def test_version_comparison():
    request = TemporalQueryInterpreter().interpret("Compare version 1 and version 3")

    assert request.mode is TemporalMode.COMPARISON

    assert request.version_numbers == (1, 3)


def test_short_version_reference():
    request = TemporalQueryInterpreter().interpret("Show policy v2")

    assert request.mode is TemporalMode.VERSION

    assert request.version_numbers == (2,)


def test_previous_version():
    request = TemporalQueryInterpreter().interpret("What was the previous security policy?")

    assert request.mode is TemporalMode.PREVIOUS


@pytest.mark.parametrize(
    "query",
    [
        "Policy on 2024-02-30",
        "Policy on 2024-13-01",
        "Policy on 2024-00-01",
    ],
)
def test_invalid_dates(query):
    request = TemporalQueryInterpreter().interpret(query)

    assert request.mode is TemporalMode.UNRESOLVED

    assert request.reason == "invalid_temporal_date"


def test_leap_year():
    request = TemporalQueryInterpreter().interpret("Policy on 2024-02-29")

    assert request.mode is TemporalMode.AS_OF

    assert request.as_of == utc(2024, 2, 29)


def test_invalid_version():
    request = TemporalQueryInterpreter().interpret("Show version 0")

    assert request.mode is TemporalMode.UNRESOLVED


def test_mixed_version_and_year():
    request = TemporalQueryInterpreter().interpret("Show version 2 from 2024")

    assert request.mode is TemporalMode.UNRESOLVED


def test_ambiguous_years():
    request = TemporalQueryInterpreter().interpret("Policy in 2024 and 2026")

    assert request.mode is TemporalMode.UNRESOLVED


def test_missing_temporal_reference():
    request = TemporalQueryInterpreter().interpret("Explain the MFA policy")

    assert request.mode is TemporalMode.UNRESOLVED


def test_empty_query():
    request = TemporalQueryInterpreter().interpret("")

    assert request.mode is TemporalMode.UNRESOLVED


def test_too_many_comparison_periods():
    request = TemporalQueryInterpreter().interpret("Compare policies in 2023, 2024 and 2025")

    assert request.mode is TemporalMode.UNRESOLVED


def test_incomplete_comparison():
    request = TemporalQueryInterpreter().interpret("Compare policy in 2024")

    assert request.mode is TemporalMode.UNRESOLVED


def test_relative_date_is_not_silently_resolved():
    request = TemporalQueryInterpreter().interpret("What was the policy last year?")

    assert request.mode is TemporalMode.UNRESOLVED

    assert request.reason == "unsupported_relative_date"


def test_incomplete_version_comparison():
    request = TemporalQueryInterpreter().interpret("Compare version 2")

    assert request.mode is TemporalMode.UNRESOLVED
