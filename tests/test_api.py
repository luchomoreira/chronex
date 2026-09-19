from datetime import timedelta
import json

import pytest

import chronex
from chronex import DetectionStatus
from chronex.exceptions import TimestampColumnNotFoundError


def test_detects_timestamp_column_by_name(tmp_path) -> None:
    csv_path = tmp_path / "named.csv"
    csv_path.write_text(
        "DateTime,temperature\n"
        "2026-01-13 10:00:00,20.1\n"
        "2026-01-13 10:05:00,20.2\n"
        "2026-01-13 10:10:00,20.3\n",
        encoding="utf-8",
    )

    profile = chronex.analyze(csv_path)

    assert profile.timestamp_column == "DateTime"
    assert profile.format_pattern == "%Y-%m-%d %H:%M:%S"
    assert profile.detected_cadence == timedelta(minutes=5)


def test_detects_timestamp_column_without_keyword(tmp_path) -> None:
    csv_path = tmp_path / "fallback.csv"
    csv_path.write_text(
        "A,B\n"
        "2026-01-13 10:00,alpha\n"
        "2026-01-13 10:05,beta\n"
        "2026-01-13 10:10,gamma\n",
        encoding="utf-8",
    )

    profile = chronex.analyze(csv_path)

    assert profile.timestamp_column == "A"


def test_multiple_temporal_columns_choose_primary_axis(tmp_path) -> None:
    csv_path = tmp_path / "multiple.csv"
    csv_path.write_text(
        "timestamp,created_at,value\n"
        "2026-01-13 10:00,13/01/2026,1\n"
        "2026-01-13 10:05,14/01/2026,2\n"
        "2026-01-13 10:10,15/01/2026,3\n",
        encoding="utf-8",
    )

    profile = chronex.analyze(csv_path)

    assert profile.timestamp_column == "timestamp"
    assert profile.temporal_columns == ("timestamp", "created_at")


def test_explicit_missing_column_raises_clear_error(tmp_path) -> None:
    csv_path = tmp_path / "data.csv"
    csv_path.write_text("when\n2026-01-13\n", encoding="utf-8")

    with pytest.raises(TimestampColumnNotFoundError, match="missing"):
        chronex.analyze(csv_path, timestamp_column="missing")


def test_semicolon_csv_and_format_utility(tmp_path) -> None:
    csv_path = tmp_path / "semicolon.csv"
    csv_path.write_text(
        "fecha;value\n13/02/2026;1\n14/02/2026;2\n15/02/2026;3\n",
        encoding="utf-8",
    )

    profile = chronex.analyze(csv_path)

    assert profile.source_delimiter == ";"
    assert profile.format_pattern == "%d/%m/%Y"
    assert chronex.uses_format(csv_path, "%d/%m/%Y") is True
    assert chronex.uses_format(csv_path, "%m/%d/%Y") is False


def test_duplicate_and_missing_slots_coexist(tmp_path) -> None:
    csv_path = tmp_path / "quality.csv"
    csv_path.write_text(
        "timestamp,value\n"
        "2026-01-13 10:00,1\n"
        "2026-01-13 10:05,2\n"
        "2026-01-13 10:05,3\n"
        "2026-01-13 10:20,4\n",
        encoding="utf-8",
    )

    profile = chronex.analyze(csv_path)

    assert profile.duplicate_count == 1
    assert profile.missing_slot_count == 2
    assert profile.temporal_coverage == pytest.approx(3 / 5)


def test_profile_serialization_and_summary(tmp_path) -> None:
    csv_path = tmp_path / "serialize.csv"
    csv_path.write_text(
        "timestamp\n2026-01-13\n2026-01-14\n2026-01-15\n",
        encoding="utf-8",
    )

    profile = chronex.analyze(csv_path)
    payload = profile.to_dict()

    assert payload["status"] == "DETECTED"
    assert payload["timezone_awareness"] == "all_naive"
    assert payload["first_timestamp"] == "2026-01-13T00:00:00"
    assert json.loads(profile.to_json())["timestamp_column"] == "timestamp"
    assert "Chronex Temporal Profile" in profile.summary()


def test_ambiguous_file_remains_ambiguous(tmp_path) -> None:
    csv_path = tmp_path / "ambiguous.csv"
    csv_path.write_text("date\n01/02/2026\n", encoding="utf-8")

    profile = chronex.analyze(csv_path)

    assert profile.status == DetectionStatus.AMBIGUOUS
    assert profile.format_pattern is None


def test_headerless_csv_is_supported(tmp_path) -> None:
    csv_path = tmp_path / "headerless.csv"
    csv_path.write_text(
        "2026-01-13 10:00,1\n"
        "2026-01-13 10:05,2\n"
        "2026-01-13 10:10,3\n",
        encoding="utf-8",
    )

    profile = chronex.analyze(csv_path)

    assert profile.timestamp_column == "column_1"
    assert profile.total_rows == 3
