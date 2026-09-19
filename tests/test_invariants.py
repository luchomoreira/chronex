from datetime import timedelta

from chronex import TemporalDirection, TemporalFormatInferer


def test_perfect_series_has_no_missing_slots() -> None:
    values = [
        "2026-01-13 00:00",
        "2026-01-13 00:05",
        "2026-01-13 00:10",
    ]

    assert TemporalFormatInferer().detect(values).missing_slot_count == 0


def test_duplicate_increments_duplicate_count() -> None:
    inferer = TemporalFormatInferer()
    original = inferer.detect(["2026-01-13", "2026-01-14", "2026-01-15"])
    duplicated = inferer.detect(
        ["2026-01-13", "2026-01-14", "2026-01-14", "2026-01-15"]
    )

    assert duplicated.duplicate_count == original.duplicate_count + 1


def test_removing_intermediate_timestamp_increments_missing_slots() -> None:
    inferer = TemporalFormatInferer()
    complete = inferer.detect(
        [
            "2026-01-13 00:00",
            "2026-01-13 00:05",
            "2026-01-13 00:10",
            "2026-01-13 00:15",
        ]
    )
    incomplete = inferer.detect(
        [
            "2026-01-13 00:00",
            "2026-01-13 00:05",
            "2026-01-13 00:15",
        ],
        expected_cadence=timedelta(minutes=5),
    )

    assert complete.missing_slot_count == 0
    assert incomplete.missing_slot_count == 1


def test_reversing_series_changes_only_directional_quality() -> None:
    inferer = TemporalFormatInferer()
    values = ["2026-01-13", "2026-01-14", "2026-01-15"]
    forward = inferer.detect(values)
    backward = inferer.detect(reversed(values))

    assert forward.format_pattern == backward.format_pattern
    assert forward.direction == TemporalDirection.ASCENDING
    assert backward.direction == TemporalDirection.DESCENDING
    assert forward.missing_slot_count == backward.missing_slot_count == 0
