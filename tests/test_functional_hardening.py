from __future__ import annotations

from datetime import datetime, timedelta
import json
from pathlib import Path

import pytest

import chronex
from chronex import (
    DetectionStatus,
    TemporalDirection,
    TemporalFormatInferer,
    TimezoneAwareness,
)
from chronex.column_detector import MAX_DISCOVERY_CANDIDATES
from chronex.file_inspector import DISCOVERY_SAMPLE_SIZE, FileInspector


def test_implicit_midnight_preserves_mixed_source_formats() -> None:
    result = TemporalFormatInferer().detect(
        [
            "2026-01-01",
            "2026-01-01 00:10:00",
            "2026-01-01 00:20:00",
        ]
    )

    assert result.status == DetectionStatus.MIXED_FORMAT
    assert result.mixed_format is True
    assert result.format_pattern is None
    assert result.source_format_variants == (
        "%Y-%m-%d",
        "%Y-%m-%d %H:%M:%S",
    )
    assert result.implicit_midnight_count == 1
    assert result.implicit_midnight_rows == (1,)
    assert result.detected_cadence == timedelta(minutes=10)
    assert result.missing_slot_count == 0
    assert result.duplicate_count == 0
    assert result.direction == TemporalDirection.ASCENDING


def test_implicit_midnight_matches_explicit_midnight_as_a_duplicate() -> None:
    result = TemporalFormatInferer().detect(
        [
            "2026-01-01",
            "2026-01-01 00:00:00",
            "2026-01-01 00:10:00",
        ]
    )

    assert result.duplicate_count == 1
    assert result.duplicates[0].timestamp == datetime(2026, 1, 1)
    assert result.duplicates[0].row_numbers == (1, 2)
    assert result.implicit_midnight_count == 1
    assert result.implicit_midnight_rows == (1,)


def test_implicit_midnight_participates_in_gap_detection() -> None:
    result = TemporalFormatInferer().detect(
        [
            "2026-01-01",
            "2026-01-01 00:10:00",
            "2026-01-01 00:30:00",
        ]
    )

    assert result.detected_cadence == timedelta(minutes=10)
    assert result.missing_slot_count == 1
    assert result.missing_ranges[0].gap_start == datetime(2026, 1, 1, 0, 20)
    assert result.missing_ranges[0].gap_end == datetime(2026, 1, 1, 0, 20)
    assert result.temporal_coverage == pytest.approx(3 / 4)


def test_implicit_midnight_works_across_a_day_boundary() -> None:
    result = TemporalFormatInferer().detect(
        [
            "2026-01-01 23:50:00",
            "2026-01-02",
            "2026-01-02 00:10:00",
        ]
    )

    assert result.detected_cadence == timedelta(minutes=10)
    assert result.missing_slot_count == 0
    assert result.direction == TemporalDirection.ASCENDING
    assert result.implicit_midnight_rows == (2,)


def test_implicit_midnight_works_in_a_descending_series() -> None:
    result = TemporalFormatInferer().detect(
        [
            "2026-01-01 00:20:00",
            "2026-01-01 00:10:00",
            "2026-01-01",
        ]
    )

    assert result.detected_cadence == timedelta(minutes=10)
    assert result.missing_slot_count == 0
    assert result.direction == TemporalDirection.DESCENDING
    assert result.implicit_midnight_rows == (3,)


@pytest.mark.parametrize(
    ("values", "expected_variants"),
    [
        (
            [
                "15/01/2026",
                "15/01/2026 00:10:00",
                "15/01/2026 00:20:00",
            ],
            ("%d/%m/%Y", "%d/%m/%Y %H:%M:%S"),
        ),
        (
            [
                "01/15/2026",
                "01/15/2026 12:10 AM",
                "01/15/2026 12:20 AM",
            ],
            ("%m/%d/%Y", "%m/%d/%Y %I:%M %p"),
        ),
        (
            [
                "2026-15-01",
                "2026-15-01 00:10:00",
                "2026-15-01 00:20:00",
            ],
            ("%Y-%d-%m", "%Y-%d-%m %H:%M:%S"),
        ),
    ],
    ids=("day-month-year", "month-day-year", "year-day-month"),
)
def test_implicit_midnight_respects_inferred_date_order(
    values: list[str],
    expected_variants: tuple[str, str],
) -> None:
    result = TemporalFormatInferer().detect(values)

    assert result.status == DetectionStatus.MIXED_FORMAT
    assert result.source_format_variants == expected_variants
    assert result.implicit_midnight_count == 1
    assert result.implicit_midnight_rows == (1,)
    assert result.detected_cadence == timedelta(minutes=10)
    assert result.missing_slot_count == 0
    assert result.direction == TemporalDirection.ASCENDING


def test_all_date_only_values_keep_daily_source_semantics() -> None:
    result = TemporalFormatInferer().detect(
        ["2026-01-01", "2026-01-02", "2026-01-03"]
    )

    assert result.status == DetectionStatus.DETECTED
    assert result.format_pattern == "%Y-%m-%d"
    assert result.source_format_variants == ("%Y-%m-%d",)
    assert result.detected_cadence == timedelta(days=1)
    assert result.implicit_midnight_count == 0
    assert result.implicit_midnight_rows == ()


def test_date_only_in_the_middle_is_a_real_midnight_reversal_without_a_false_gap() -> None:
    result = TemporalFormatInferer().detect(
        [
            "2026-01-01 00:10:00",
            "2026-01-01",
            "2026-01-01 00:20:00",
        ]
    )

    assert result.status == DetectionStatus.MIXED_FORMAT
    assert result.source_format_variants == (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
    )
    assert result.implicit_midnight_rows == (2,)
    assert result.direction == TemporalDirection.UNORDERED
    assert result.reversal_count == 1
    assert result.reversals[0].row_number == 2
    assert result.detected_cadence == timedelta(minutes=10)
    assert result.missing_slot_count == 0
    assert result.missing_ranges == ()
    assert result.temporal_coverage == 1.0


def test_implicit_midnight_does_not_hide_implicit_seconds() -> None:
    result = TemporalFormatInferer().detect(
        [
            "2026-01-01 00:00",
            "2026-01-01 00:10:00",
            "2026-01-01 00:20:00",
        ]
    )

    assert result.status == DetectionStatus.MIXED_FORMAT
    assert result.source_format_variants == (
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %H:%M:%S",
    )
    assert result.implicit_midnight_count == 0
    assert result.implicit_midnight_rows == ()


def test_mixed_aware_and_naive_coverage_is_unknown() -> None:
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
    assert result.direction == TemporalDirection.UNKNOWN
    assert result.detected_cadence is None
    assert result.temporal_coverage is None


def test_coverage_is_unknown_without_a_safe_cadence() -> None:
    single = TemporalFormatInferer().detect(["2026-01-13"])
    no_match = TemporalFormatInferer().detect([])

    assert single.detected_cadence is None
    assert single.temporal_coverage is None
    assert no_match.temporal_coverage is None


def test_perfect_series_keeps_full_temporal_coverage() -> None:
    result = TemporalFormatInferer().detect(
        [
            "2026-01-13 00:00",
            "2026-01-13 00:10",
            "2026-01-13 00:20",
        ]
    )

    assert result.detected_cadence == timedelta(minutes=10)
    assert result.temporal_coverage == 1.0


def test_missing_slot_reduces_temporal_coverage() -> None:
    result = TemporalFormatInferer().detect(
        [
            "2026-01-13 00:00",
            "2026-01-13 00:10",
            "2026-01-13 00:30",
        ]
    )

    assert result.missing_slot_count == 1
    assert result.temporal_coverage == pytest.approx(3 / 4)


@pytest.mark.parametrize(
    "expected_cadence",
    [timedelta(0), timedelta(minutes=-5)],
    ids=("zero", "negative"),
)
@pytest.mark.parametrize(
    "values",
    [
        ["2026-01-13"],
        ["2026-01-13", "2026-01-14"],
    ],
    ids=("one-timestamp", "two-timestamps"),
)
def test_non_positive_expected_cadence_is_always_rejected(
    values: list[str],
    expected_cadence: timedelta,
) -> None:
    with pytest.raises(ValueError, match="expected_cadence"):
        TemporalFormatInferer().detect(
            values,
            expected_cadence=expected_cadence,
        )


@pytest.mark.parametrize("values", [[], ["not a timestamp"]])
def test_expected_cadence_is_validated_before_structural_early_returns(
    values: list[str],
) -> None:
    with pytest.raises(ValueError, match="expected_cadence"):
        TemporalFormatInferer().detect(values, expected_cadence=timedelta(0))


def test_positive_expected_cadence_uses_the_normal_gap_engine() -> None:
    result = TemporalFormatInferer().detect(
        ["2026-01-13 10:00", "2026-01-13 10:10"],
        expected_cadence=timedelta(minutes=5),
    )

    assert result.detected_cadence == timedelta(minutes=5)
    assert result.missing_slot_count == 1
    assert result.temporal_coverage == pytest.approx(2 / 3)


def test_uses_format_remains_strict_for_date_only_and_datetime_rows(
    tmp_path: Path,
) -> None:
    csv_path = tmp_path / "mixed_precision.csv"
    csv_path.write_text(
        "timestamp\n"
        "2026-01-01\n"
        "2026-01-01 00:10:00\n"
        "2026-01-01 00:20:00\n",
        encoding="utf-8",
    )

    assert (
        chronex.uses_format(
            csv_path,
            "%Y-%m-%d %H:%M:%S",
            timestamp_column="timestamp",
        )
        is False
    )
    assert (
        chronex.uses_format(
            csv_path,
            "%Y-%m-%d",
            timestamp_column="timestamp",
        )
        is False
    )


def test_unknown_coverage_and_implicit_metadata_serialize_cleanly(
    tmp_path: Path,
) -> None:
    csv_path = tmp_path / "mixed_awareness.csv"
    csv_path.write_text(
        "timestamp\n"
        "2026-01-01\n"
        "2026-01-01T00:10:00Z\n"
        "2026-01-01T00:20:00Z\n",
        encoding="utf-8",
    )

    profile = chronex.analyze(csv_path, timestamp_column="timestamp")
    payload = profile.to_dict()
    json_payload = json.loads(profile.to_json())

    assert profile.status == DetectionStatus.MIXED_FORMAT
    assert profile.timezone_awareness == TimezoneAwareness.MIXED_AWARENESS
    assert profile.temporal_coverage is None
    assert profile.implicit_midnight_count == 1
    assert profile.implicit_midnight_rows == (1,)
    assert profile.source_format_variants == (
        "%Y-%m-%d",
        "%Y-%m-%dT%H:%M:%S%z",
    )
    assert payload["temporal_coverage"] is None
    assert payload["implicit_midnight_count"] == 1
    assert payload["implicit_midnight_rows"] == [1]
    assert payload["source_format_variants"] == [
        "%Y-%m-%d",
        "%Y-%m-%dT%H:%M:%S%z",
    ]
    assert json_payload["temporal_coverage"] is None
    assert "temporal_coverage: unknown" in profile.summary()


def test_auto_discovery_samples_bounded_rows_and_fully_analyzes_at_most_three_columns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    csv_path = tmp_path / "wide.csv"
    headers = (
        "timestamp",
        "date_1",
        "date_2",
        "date_3",
        "date_4",
        "date_5",
        "power",
        "temperature",
        "status",
        "device",
        "batch",
        "note",
    )
    start = datetime(2026, 1, 1)
    rows = []
    for index in range(130):
        timestamp = (start + timedelta(minutes=5 * index)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        date_value = (start + timedelta(days=index)).strftime("%Y-%m-%d")
        rows.append(
            (
                timestamp,
                date_value,
                date_value,
                date_value,
                date_value,
                date_value,
                str(100 + index),
                str(20 + index % 4),
                "OK",
                f"device-{index % 3}",
                f"batch-{index % 5}",
                "stable",
            )
        )
    _write_csv(csv_path, headers, rows)

    original_inspect_sample = FileInspector.inspect_sample
    original_inspect = FileInspector.inspect
    original_detect = TemporalFormatInferer.detect
    sample_observations: list[tuple[int, int]] = []
    selected_column_calls: list[tuple[str, ...] | None] = []
    full_inference_sizes: list[int] = []

    def tracking_inspect_sample(
        self,
        file_path,
        *,
        sample_size=DISCOVERY_SAMPLE_SIZE,
    ):
        sample = original_inspect_sample(self, file_path, sample_size=sample_size)
        sample_observations.append((sample_size, sample.sampled_row_count))
        return sample

    def tracking_inspect(self, file_path, *, selected_columns=None):
        selected_column_calls.append(selected_columns)
        return original_inspect(self, file_path, selected_columns=selected_columns)

    def counting_detect(self, timestamps, *, expected_cadence=None):
        values = tuple(timestamps)
        full_inference_sizes.append(len(values))
        return original_detect(
            self,
            values,
            expected_cadence=expected_cadence,
        )

    monkeypatch.setattr(FileInspector, "inspect_sample", tracking_inspect_sample)
    monkeypatch.setattr(FileInspector, "inspect", tracking_inspect)
    monkeypatch.setattr(TemporalFormatInferer, "detect", counting_detect)

    profile = chronex.analyze(csv_path)

    assert profile.timestamp_column == "timestamp"
    assert DISCOVERY_SAMPLE_SIZE == 64
    assert MAX_DISCOVERY_CANDIDATES == 3
    assert sample_observations == [(DISCOVERY_SAMPLE_SIZE, DISCOVERY_SAMPLE_SIZE)]
    assert len(selected_column_calls) == 1
    selected_columns = selected_column_calls[0]
    assert selected_columns is not None
    assert "timestamp" in selected_columns
    assert len(selected_columns) <= MAX_DISCOVERY_CANDIDATES
    assert "power" not in selected_columns
    assert "status" not in selected_columns
    assert 1 <= len(full_inference_sizes) <= MAX_DISCOVERY_CANDIDATES
    assert set(full_inference_sizes) == {130}


def test_auto_discovery_can_find_a_temporal_column_without_header_evidence(
    tmp_path: Path,
) -> None:
    csv_path = tmp_path / "unhelpful_headers.csv"
    _write_csv(
        csv_path,
        ("A", "B", "C", "D"),
        tuple(
            (
                str(index),
                "stable",
                f"2026-01-13 10:{index * 5:02d}:00",
                str(20 + index),
            )
            for index in range(6)
        ),
    )

    profile = chronex.analyze(csv_path)

    assert profile.timestamp_column == "C"
    assert profile.detected_cadence == timedelta(minutes=5)


def test_auto_discovery_preserves_primary_axis_selection_with_two_temporal_columns(
    tmp_path: Path,
) -> None:
    csv_path = tmp_path / "two_temporal_columns.csv"
    _write_csv(
        csv_path,
        ("timestamp", "created_at", "value"),
        (
            ("2026-01-13 10:00", "13/01/2026", "1"),
            ("2026-01-13 10:05", "14/01/2026", "2"),
            ("2026-01-13 10:10", "15/01/2026", "3"),
        ),
    )

    profile = chronex.analyze(csv_path)

    assert profile.timestamp_column == "timestamp"
    assert profile.temporal_columns == ("timestamp", "created_at")


def test_header_keyword_cannot_rescue_non_temporal_content(tmp_path: Path) -> None:
    csv_path = tmp_path / "misleading_header.csv"
    _write_csv(
        csv_path,
        ("timestamp_status", "C", "value"),
        (
            ("OK", "2026-01-13 10:00", "1"),
            ("FAIL", "2026-01-13 10:05", "2"),
            ("OK", "2026-01-13 10:10", "3"),
        ),
    )

    profile = chronex.analyze(csv_path)

    assert profile.timestamp_column == "C"


def test_late_mixed_and_invalid_rows_are_analyzed_on_the_full_series(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    csv_path = tmp_path / "late_quality_evidence.csv"
    start = datetime(2026, 1, 1)
    timestamp_values = [
        (start + timedelta(minutes=10 * index)).strftime("%Y-%m-%d %H:%M:%S")
        for index in range(68)
    ]
    timestamp_values.extend(("2026-01-01", "not a timestamp"))
    _write_csv(
        csv_path,
        ("timestamp", "power", "status"),
        tuple(
            (timestamp, str(100 + index), "OK")
            for index, timestamp in enumerate(timestamp_values)
        ),
    )

    original_detect = TemporalFormatInferer.detect
    inference_sizes: list[int] = []

    def counting_detect(self, timestamps, *, expected_cadence=None):
        values = tuple(timestamps)
        inference_sizes.append(len(values))
        return original_detect(
            self,
            values,
            expected_cadence=expected_cadence,
        )

    monkeypatch.setattr(TemporalFormatInferer, "detect", counting_detect)

    profile = chronex.analyze(csv_path)

    assert inference_sizes
    assert set(inference_sizes) == {70}
    assert len(inference_sizes) <= MAX_DISCOVERY_CANDIDATES
    assert profile.status == DetectionStatus.MIXED_FORMAT
    assert profile.valid_timestamp_count == 69
    assert profile.invalid_timestamp_count == 1
    assert profile.invalid_rows == (70,)
    assert profile.invalid_values == ("not a timestamp",)
    assert profile.source_format_variants == (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
    )
    assert profile.implicit_midnight_count == 1
    assert profile.implicit_midnight_rows == (69,)


def test_explicit_timestamp_column_skips_sampling_and_other_columns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    csv_path = tmp_path / "explicit_fast_path.csv"
    _write_csv(
        csv_path,
        ("timestamp", "created_at", "value"),
        (
            ("2026-01-13 10:00", "13/01/2026", "1"),
            ("2026-01-13 10:05", "14/01/2026", "2"),
            ("2026-01-13 10:10", "15/01/2026", "3"),
        ),
    )

    original_inspect = FileInspector.inspect
    original_detect = TemporalFormatInferer.detect
    selected_column_calls: list[tuple[str, ...] | None] = []
    inference_sizes: list[int] = []

    def unexpected_sample(*args, **kwargs):
        raise AssertionError("explicit timestamp_column must skip discovery sampling")

    def tracking_inspect(self, file_path, *, selected_columns=None):
        selected_column_calls.append(selected_columns)
        return original_inspect(self, file_path, selected_columns=selected_columns)

    def counting_detect(self, timestamps, *, expected_cadence=None):
        values = tuple(timestamps)
        inference_sizes.append(len(values))
        return original_detect(
            self,
            values,
            expected_cadence=expected_cadence,
        )

    monkeypatch.setattr(FileInspector, "inspect_sample", unexpected_sample)
    monkeypatch.setattr(FileInspector, "inspect", tracking_inspect)
    monkeypatch.setattr(TemporalFormatInferer, "detect", counting_detect)

    profile = chronex.analyze(csv_path, timestamp_column="timestamp")

    assert profile.timestamp_column == "timestamp"
    assert selected_column_calls == [("timestamp",)]
    assert inference_sizes == [3]


def _write_csv(
    path: Path,
    headers: tuple[str, ...],
    rows: tuple[tuple[str, ...], ...] | list[tuple[str, ...]],
) -> None:
    path.write_text(
        ",".join(headers)
        + "\n"
        + "\n".join(",".join(row) for row in rows)
        + "\n",
        encoding="utf-8",
    )
