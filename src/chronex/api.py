"""Small public API over the composable Chronex internals."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from .cadence import validate_expected_cadence
from .column_detector import TimestampColumnDetector
from .exceptions import NoTemporalColumnFoundError, TimestampColumnAmbiguousError
from .file_inspector import FileInspector
from .inference import TemporalFormatInferer
from .models import DetectionResult, DetectionStatus, TemporalProfile
from .policy import InferencePolicy


def analyze(
    file_path: str | Path,
    *,
    timestamp_column: str | None = None,
    expected_cadence: timedelta | None = None,
    discover_other_temporal_columns: bool = False,
    inference_policy: InferencePolicy | None = None,
    minimum_parse_ratio: float | None = None,
) -> TemporalProfile:
    """Analyze a CSV and return its complete temporal profile.

    Only ``file_path`` is required. An explicit ``timestamp_column`` is always
    honored and never silently replaced.
    """

    validate_expected_cadence(expected_cadence)
    inspector = FileInspector()
    inferer = TemporalFormatInferer(
        inference_policy=inference_policy,
        minimum_parse_ratio=minimum_parse_ratio,
    )
    detector = TimestampColumnDetector(inferer=inferer)

    if timestamp_column is None:
        # Sampling only ranks column candidates. Every diagnostic below is
        # computed from all rows of the bounded finalist set.
        sample = inspector.inspect_sample(file_path)
        rankings = detector.rank_candidates(sample)
        finalist_columns = tuple(item.column_name for item in rankings)
        data = inspector.inspect(file_path, selected_columns=finalist_columns)
    else:
        selected_columns = (
            None
            if discover_other_temporal_columns
            else (timestamp_column,)
        )
        data = inspector.inspect(file_path, selected_columns=selected_columns)

    column_detection = detector.detect(
        data,
        timestamp_column,
        discover_other_temporal_columns=discover_other_temporal_columns,
    )
    result = column_detection.primary.detection_result
    if expected_cadence is not None:
        # Re-run only the selected column; discovery remains based on observed data.
        result = inferer.detect(
            data.columns[column_detection.primary.column_name],
            expected_cadence=expected_cadence,
        )
    return _to_profile(
        result,
        timestamp_column=column_detection.primary.column_name,
        temporal_columns=column_detection.temporal_columns,
        source_encoding=data.encoding,
        source_delimiter=data.delimiter,
    )


def uses_format(
    file_path: str | Path,
    expected_format: str,
    *,
    timestamp_column: str | None = None,
    maximum_invalid_ratio: float = 0.0,
) -> bool:
    """Validate an expected format under an explicit invalid-row tolerance.

    By default every row must be valid. ``maximum_invalid_ratio`` can relax
    validation without changing the inference policy used by :func:`analyze`.
    """

    if not 0.0 <= maximum_invalid_ratio <= 1.0:
        raise ValueError("maximum_invalid_ratio must be between 0.0 and 1.0")
    try:
        profile = analyze(file_path, timestamp_column=timestamp_column)
    except (NoTemporalColumnFoundError, TimestampColumnAmbiguousError):
        return False
    invalid_ratio = (
        profile.invalid_timestamp_count / profile.total_rows
        if profile.total_rows
        else 1.0
    )
    return (
        profile.status == DetectionStatus.DETECTED
        and profile.format_pattern == expected_format
        and not profile.mixed_format
        and invalid_ratio <= maximum_invalid_ratio
    )


def _to_profile(
    result: DetectionResult,
    *,
    timestamp_column: str,
    temporal_columns: tuple[str, ...],
    source_encoding: str,
    source_delimiter: str,
) -> TemporalProfile:
    return TemporalProfile(
        timestamp_column=timestamp_column,
        temporal_columns=temporal_columns,
        status=result.status,
        format_pattern=result.format_pattern,
        confidence=result.confidence,
        direction=result.direction,
        detected_cadence=result.detected_cadence,
        first_timestamp=result.first_timestamp,
        last_timestamp=result.last_timestamp,
        total_rows=result.total_rows,
        valid_timestamp_count=result.valid_timestamp_count,
        invalid_timestamp_count=result.invalid_timestamp_count,
        invalid_rows=result.invalid_rows,
        invalid_values=result.invalid_values,
        duplicate_count=result.duplicate_count,
        duplicates=result.duplicates,
        missing_slot_count=result.missing_slot_count,
        missing_ranges=result.missing_ranges,
        reversal_count=result.reversal_count,
        reversals=result.reversals,
        temporal_coverage=result.temporal_coverage,
        mixed_format=result.mixed_format,
        format_segments=result.format_segments,
        candidates=result.candidates,
        temporal_precision=result.temporal_precision,
        timezone=result.timezone,
        timezone_awareness=result.timezone_awareness,
        source_encoding=source_encoding,
        source_delimiter=source_delimiter,
        source_format_variants=result.source_format_variants,
        implicit_midnight_count=result.implicit_midnight_count,
        implicit_midnight_rows=result.implicit_midnight_rows,
    )
