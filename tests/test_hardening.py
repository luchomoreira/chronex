from __future__ import annotations

from datetime import timedelta

import pytest

import chronex
from chronex import (
    DetectionStatus,
    TemporalDirection,
    TemporalFormatInferer,
    TimezoneAwareness,
)
from chronex.file_inspector import FileInspector


LOW_PARSE_VALUES = ["2026-01-13 10:00:00", *("garbage" for _ in range(9))]


def test_low_parse_ratio_is_not_detected() -> None:
    result = TemporalFormatInferer().detect(LOW_PARSE_VALUES)

    assert result.status == DetectionStatus.NO_MATCH
    assert result.format_pattern is None
    assert result.valid_timestamp_count == 1
    assert result.invalid_timestamp_count == 9
    assert result.confidence == 0.0


def test_empty_rows_cannot_bypass_minimum_parse_ratio() -> None:
    result = TemporalFormatInferer().detect(
        ["2026-01-13 10:00:00", *("" for _ in range(9))]
    )

    assert result.status == DetectionStatus.NO_MATCH
    assert result.candidates[0].parse_ratio == 1.0
    assert result.candidates[0].row_coverage == 0.1


def test_minimum_parse_ratio_is_configurable() -> None:
    values = [
        "2026-01-13 10:00:00",
        "2026-01-13 10:05:00",
        "2026-01-13 10:10:00",
        "garbage",
    ]

    default_result = TemporalFormatInferer().detect(values)
    strict_result = TemporalFormatInferer(minimum_parse_ratio=0.80).detect(values)

    assert default_result.status == DetectionStatus.DETECTED
    assert strict_result.status == DetectionStatus.NO_MATCH


def test_uses_format_rejects_low_parse_ratio(tmp_path) -> None:
    csv_path = tmp_path / "low_parse.csv"
    csv_path.write_text(
        "timestamp\n" + "\n".join(LOW_PARSE_VALUES) + "\n",
        encoding="utf-8",
    )

    profile = chronex.analyze(csv_path)

    assert profile.status == DetectionStatus.NO_MATCH
    assert profile.valid_timestamp_count == 1
    assert chronex.uses_format(csv_path, "%Y-%m-%d %H:%M:%S") is False


def test_uses_format_is_strict_but_has_explicit_tolerance(tmp_path) -> None:
    csv_path = tmp_path / "one_invalid.csv"
    csv_path.write_text(
        "timestamp\n"
        "2026-01-13 10:00:00\n"
        "2026-01-13 10:05:00\n"
        "2026-01-13 10:10:00\n"
        "garbage\n",
        encoding="utf-8",
    )

    assert chronex.uses_format(csv_path, "%Y-%m-%d %H:%M:%S") is False
    assert (
        chronex.uses_format(
            csv_path,
            "%Y-%m-%d %H:%M:%S",
            maximum_invalid_ratio=0.25,
        )
        is True
    )


def test_one_alternate_format_row_is_mixed() -> None:
    result = TemporalFormatInferer().detect(
        ["13/02/2026", "14/02/2026", "15/02/2026", "02/16/2026"]
    )

    assert result.status == DetectionStatus.MIXED_FORMAT
    assert result.mixed_format is True
    segments = [
        (item.segment_start, item.segment_end, item.format_pattern)
        for item in result.format_segments
    ]
    assert segments == [
        (1, 3, "%d/%m/%Y"),
        (4, 4, "%m/%d/%Y"),
    ]


def test_garbage_is_invalid_but_not_mixed() -> None:
    result = TemporalFormatInferer().detect(
        ["13/02/2026", "14/02/2026", "garbage", "16/02/2026"]
    )

    assert result.status == DetectionStatus.DETECTED
    assert result.mixed_format is False
    assert result.invalid_rows == (3,)
    assert result.invalid_values == ("garbage",)


def test_uses_format_rejects_mixed_file(tmp_path) -> None:
    csv_path = tmp_path / "mixed.csv"
    csv_path.write_text(
        "date\n13/02/2026\n14/02/2026\n02/15/2026\n16/02/2026\n",
        encoding="utf-8",
    )

    assert chronex.uses_format(csv_path, "%d/%m/%Y") is False


def test_mixed_aware_and_naive_is_structured_not_a_crash() -> None:
    result = TemporalFormatInferer().detect(
        [
            "2026-01-13T10:00:00Z",
            "2026-01-13T10:05:00Z",
            "2026-01-13T10:10:00",
            "2026-01-13T10:15:00",
        ]
    )

    assert result.status == DetectionStatus.MIXED_FORMAT
    assert result.timezone_awareness == TimezoneAwareness.MIXED_AWARENESS
    assert result.timezone == "mixed"
    assert result.direction == TemporalDirection.UNKNOWN
    assert result.detected_cadence is None


def test_all_aware_timestamps_work_normally() -> None:
    result = TemporalFormatInferer().detect(
        [
            "2026-01-13T10:00:00+00:00",
            "2026-01-13T10:05:00+00:00",
            "2026-01-13T10:10:00+00:00",
        ]
    )

    assert result.status == DetectionStatus.DETECTED
    assert result.timezone_awareness == TimezoneAwareness.ALL_AWARE
    assert result.direction == TemporalDirection.ASCENDING
    assert result.detected_cadence == timedelta(minutes=5)


def test_different_aware_offsets_are_compared_as_absolute_instants() -> None:
    result = TemporalFormatInferer().detect(
        [
            "2026-01-13T10:00:00+00:00",
            "2026-01-13T11:05:00+01:00",
            "2026-01-13T12:10:00+02:00",
        ]
    )

    assert result.status == DetectionStatus.DETECTED
    assert result.timezone_awareness == TimezoneAwareness.ALL_AWARE
    assert result.direction == TemporalDirection.ASCENDING
    assert result.detected_cadence == timedelta(minutes=5)


def test_explicit_timestamp_column_uses_single_inference_call(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    csv_path = tmp_path / "wide.csv"
    headers = ["timestamp", *(f"col_{index}" for index in range(10))]
    rows = [
        [
            f"2026-01-13 10:{minute:02d}:00",
            *(f"13/01/2026" for _ in range(10)),
        ]
        for minute in (0, 5, 10)
    ]
    csv_path.write_text(
        ",".join(headers)
        + "\n"
        + "\n".join(",".join(row) for row in rows)
        + "\n",
        encoding="utf-8",
    )
    original_detect = TemporalFormatInferer.detect
    original_inspect = FileInspector.inspect
    calls: list[int] = []
    selected_column_calls: list[tuple[str, ...] | None] = []

    def counting_detect(self, timestamps, *, expected_cadence=None):
        values = tuple(timestamps)
        calls.append(len(values))
        return original_detect(
            self,
            values,
            expected_cadence=expected_cadence,
        )

    def selective_inspect(self, file_path, *, selected_columns=None):
        selected_column_calls.append(selected_columns)
        data = original_inspect(
            self,
            file_path,
            selected_columns=selected_columns,
        )
        assert tuple(data.columns) == ("timestamp",)
        return data

    monkeypatch.setattr(TemporalFormatInferer, "detect", counting_detect)
    monkeypatch.setattr(FileInspector, "inspect", selective_inspect)

    profile = chronex.analyze(csv_path, timestamp_column="timestamp")

    assert profile.timestamp_column == "timestamp"
    assert profile.temporal_columns == ("timestamp",)
    assert calls == [3]
    assert selected_column_calls == [("timestamp",)]


def test_explicit_discovery_of_other_temporal_columns_is_opt_in(tmp_path) -> None:
    csv_path = tmp_path / "other_temporal.csv"
    csv_path.write_text(
        "timestamp,created_at,value\n"
        "2026-01-13 10:00,13/01/2026,1\n"
        "2026-01-13 10:05,14/01/2026,2\n"
        "2026-01-13 10:10,15/01/2026,3\n",
        encoding="utf-8",
    )

    fast = chronex.analyze(csv_path, timestamp_column="timestamp")
    discovered = chronex.analyze(
        csv_path,
        timestamp_column="timestamp",
        discover_other_temporal_columns=True,
    )

    assert fast.temporal_columns == ("timestamp",)
    assert discovered.temporal_columns == ("timestamp", "created_at")


def test_inserting_garbage_cannot_improve_confidence() -> None:
    inferer = TemporalFormatInferer()
    clean = inferer.detect(
        [
            "2026-01-13 10:00:00",
            "2026-01-13 10:05:00",
            "2026-01-13 10:10:00",
        ]
    )
    dirty = inferer.detect(
        [
            "2026-01-13 10:00:00",
            "garbage",
            "2026-01-13 10:05:00",
            "2026-01-13 10:10:00",
        ]
    )

    assert dirty.confidence <= clean.confidence
    assert dirty.candidates[0].parse_ratio < clean.candidates[0].parse_ratio


def test_adding_compatible_row_does_not_reduce_parse_ratio() -> None:
    inferer = TemporalFormatInferer()
    shorter = inferer.detect(["2026-01-13", "2026-01-14"])
    extended = inferer.detect(["2026-01-13", "2026-01-14", "2026-01-15"])

    assert extended.candidates[0].parse_ratio >= shorter.candidates[0].parse_ratio


def test_lower_parse_ratio_does_not_win_on_continuity_alone() -> None:
    result = TemporalFormatInferer().detect(
        ["01/02/2026", "02/02/2026", "03/02/2026", "13/02/2026"]
    )

    highest_parse_ratio = max(item.parse_ratio for item in result.candidates)
    assert result.candidates[0].parse_ratio == highest_parse_ratio
    assert result.format_pattern == "%d/%m/%Y"


def test_duplicate_does_not_change_format_pattern() -> None:
    inferer = TemporalFormatInferer()
    original = inferer.detect(["2026-01-13", "2026-01-14", "2026-01-15"])
    duplicated = inferer.detect(
        ["2026-01-13", "2026-01-14", "2026-01-14", "2026-01-15"]
    )

    assert duplicated.format_pattern == original.format_pattern
    assert duplicated.duplicate_count == original.duplicate_count + 1


def test_invalid_tolerance_must_be_a_ratio(tmp_path) -> None:
    csv_path = tmp_path / "data.csv"
    csv_path.write_text("timestamp\n2026-01-13\n", encoding="utf-8")

    with pytest.raises(ValueError, match="maximum_invalid_ratio"):
        chronex.uses_format(csv_path, "%Y-%m-%d", maximum_invalid_ratio=1.1)
