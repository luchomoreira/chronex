from datetime import timedelta

import pytest

from chronex import DetectionStatus, TemporalDirection, TemporalFormatInferer


@pytest.fixture
def inferer() -> TemporalFormatInferer:
    return TemporalFormatInferer()


def test_full_series_resolves_year_month_day(inferer: TemporalFormatInferer) -> None:
    result = inferer.detect(["2026-01-01", "2026-01-02", "2026-01-03"])

    assert result.status == DetectionStatus.DETECTED
    assert result.format_pattern == "%Y-%m-%d"
    assert result.candidates[0].score > result.candidates[1].score


def test_continuity_resolves_day_month_year(inferer: TemporalFormatInferer) -> None:
    result = inferer.detect(["01/02/2026", "02/02/2026", "03/02/2026"])

    assert result.status == DetectionStatus.DETECTED
    assert result.format_pattern == "%d/%m/%Y"


def test_single_ambiguous_value_is_not_guessed(inferer: TemporalFormatInferer) -> None:
    result = inferer.detect(["01/02/2026"])

    assert result.status == DetectionStatus.AMBIGUOUS
    assert result.format_pattern is None
    assert result.confidence < 0.5


def test_component_over_twelve_is_deterministic(inferer: TemporalFormatInferer) -> None:
    result = inferer.detect(["2026-15-02"])

    assert result.status == DetectionStatus.DETECTED
    assert result.format_pattern == "%Y-%d-%m"
    assert result.candidates[0].deterministic_evidence > 0


def test_five_minute_cadence_and_missing_slots(inferer: TemporalFormatInferer) -> None:
    result = inferer.detect(
        [
            "2026-01-13 10:00",
            "2026-01-13 10:05",
            "2026-01-13 10:20",
        ]
    )

    assert result.format_pattern == "%Y-%m-%d %H:%M"
    assert result.detected_cadence == timedelta(minutes=5)
    assert result.missing_slot_count == 2
    assert result.missing_ranges[0].gap_start.minute == 10
    assert result.missing_ranges[0].gap_end.minute == 15
    assert result.temporal_coverage == pytest.approx(3 / 5)


def test_duplicates_are_timestamp_duplicates(inferer: TemporalFormatInferer) -> None:
    result = inferer.detect(
        ["2026-01-13", "2026-01-14", "2026-01-14", "2026-01-15"]
    )

    assert result.duplicate_count == 1
    assert result.duplicates[0].row_numbers == (2, 3)
    assert result.duplicates[0].occurrences == 2


def test_ascending_and_descending_are_supported(inferer: TemporalFormatInferer) -> None:
    ascending = inferer.detect(["2026-01-13", "2026-01-14", "2026-01-15"])
    descending = inferer.detect(["2026-01-15", "2026-01-14", "2026-01-13"])

    assert ascending.direction == TemporalDirection.ASCENDING
    assert descending.direction == TemporalDirection.DESCENDING
    assert ascending.format_pattern == descending.format_pattern == "%Y-%m-%d"


def test_reversal_is_reported_without_false_gap(inferer: TemporalFormatInferer) -> None:
    result = inferer.detect(
        [
            "2026-01-13 10:00",
            "2026-01-13 10:05",
            "2026-01-13 10:10",
            "2026-01-13 09:55",
            "2026-01-13 10:15",
        ]
    )

    assert result.direction == TemporalDirection.ASCENDING
    assert result.reversal_count == 1
    assert result.reversals[0].row_number == 4
    assert result.missing_slot_count == 0


def test_unordered_series_with_equal_endpoints_reports_reversal(
    inferer: TemporalFormatInferer,
) -> None:
    result = inferer.detect(
        [
            "2026-01-13 00:00:00",
            "2026-01-13 00:10:00",
            "2026-01-13 00:00:00",
        ]
    )

    assert result.direction == TemporalDirection.UNORDERED
    assert result.reversal_count == 1
    assert result.reversals[0].row_number == 3


def test_duplicate_values_do_not_create_false_reversals(
    inferer: TemporalFormatInferer,
) -> None:
    ascending = inferer.detect(
        ["2026-01-13", "2026-01-13", "2026-01-14", "2026-01-15"]
    )

    assert ascending.direction == TemporalDirection.ASCENDING
    assert ascending.reversal_count == 0


def test_invalid_calendar_date_does_not_abort(inferer: TemporalFormatInferer) -> None:
    result = inferer.detect(["28/02/2026", "31/02/2026", "01/03/2026"])

    assert result.status == DetectionStatus.DETECTED
    assert result.format_pattern == "%d/%m/%Y"
    assert result.invalid_timestamp_count == 1
    assert result.invalid_rows == (2,)
    assert result.invalid_values == ("31/02/2026",)


def test_mixed_format_segments_are_explicit(inferer: TemporalFormatInferer) -> None:
    result = inferer.detect(
        ["13/02/2026", "14/02/2026", "02/15/2026", "02/16/2026"]
    )

    assert result.status == DetectionStatus.MIXED_FORMAT
    assert result.mixed_format is True
    assert result.format_pattern is None
    segments = [
        (item.segment_start, item.segment_end, item.format_pattern)
        for item in result.format_segments
    ]
    assert segments == [
        (1, 2, "%d/%m/%Y"),
        (3, 4, "%m/%d/%Y"),
    ]


@pytest.mark.parametrize(
    ("values", "expected_format"),
    [
        (
            [
                "2026-01-13 10:00:00",
                "2026-01-13 10:05:00",
                "2026-01-13 10:10:00",
            ],
            "%Y-%m-%d %H:%M:%S",
        ),
        (
            [
                "13/02/2026 01:00:00 PM",
                "14/02/2026 01:00:00 PM",
                "15/02/2026 01:00:00 PM",
            ],
            "%d/%m/%Y %I:%M:%S %p",
        ),
        (
            [
                "2026-01-13T10:00:00",
                "2026-01-13T10:05:00",
                "2026-01-13T10:10:00",
            ],
            "%Y-%m-%dT%H:%M:%S",
        ),
    ],
)
def test_required_time_formats(
    inferer: TemporalFormatInferer,
    values: list[str],
    expected_format: str,
) -> None:
    assert inferer.detect(values).format_pattern == expected_format


def test_timezone_is_preserved_when_explicit(inferer: TemporalFormatInferer) -> None:
    result = inferer.detect(
        [
            "2026-01-13T10:00:00Z",
            "2026-01-13T10:05:00Z",
            "2026-01-13T10:10:00Z",
        ]
    )

    assert result.format_pattern == "%Y-%m-%dT%H:%M:%S%z"
    assert result.timezone == "UTC"


def test_no_structural_match_is_reported(inferer: TemporalFormatInferer) -> None:
    result = inferer.detect(["not a date", "still not a date"])

    assert result.status == DetectionStatus.NO_MATCH
    assert result.invalid_rows == (1, 2)


def test_expected_cadence_uses_same_engine(inferer: TemporalFormatInferer) -> None:
    result = inferer.detect(
        ["2026-01-13 10:00", "2026-01-13 10:10"],
        expected_cadence=timedelta(minutes=5),
    )

    assert result.detected_cadence == timedelta(minutes=5)
    assert result.missing_slot_count == 1
