"""Public immutable value models used by Chronex."""

from __future__ import annotations

from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, timedelta
from enum import StrEnum
import json


class DetectionStatus(StrEnum):
    """Possible outcomes of temporal format inference."""

    DETECTED = "DETECTED"
    AMBIGUOUS = "AMBIGUOUS"
    NO_MATCH = "NO_MATCH"
    MIXED_FORMAT = "MIXED_FORMAT"


class TemporalDirection(StrEnum):
    """Dominant ordering of a temporal series."""

    ASCENDING = "ascending"
    DESCENDING = "descending"
    UNORDERED = "unordered"
    UNKNOWN = "unknown"


class TimezoneAwareness(StrEnum):
    """Consistency of timezone awareness across parsed timestamps."""

    ALL_NAIVE = "all_naive"
    ALL_AWARE = "all_aware"
    MIXED_AWARENESS = "mixed_awareness"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class DuplicateTimestamp:
    timestamp: datetime
    row_numbers: tuple[int, ...]
    occurrences: int


@dataclass(frozen=True, slots=True)
class MissingRange:
    gap_start: datetime
    gap_end: datetime
    gap_duration: timedelta
    missing_slot_count: int


@dataclass(frozen=True, slots=True)
class Reversal:
    row_number: int
    previous_timestamp: datetime
    timestamp: datetime


@dataclass(frozen=True, slots=True)
class FormatSegment:
    segment_start: int
    segment_end: int
    format_pattern: str


@dataclass(frozen=True, slots=True)
class FormatCandidate:
    """Auditable metrics for one exact ``strptime`` candidate."""

    format_pattern: str
    parse_ratio: float
    valid_count: int
    invalid_count: int
    row_coverage: float
    monotonic_ratio: float
    cadence_exact_ratio: float
    cadence_multiple_ratio: float
    temporal_coverage: float | None
    estimated_missing_slots: int
    duplicate_count: int
    reversal_count: int
    deterministic_evidence: float
    score: float


@dataclass(frozen=True, slots=True)
class DetectionResult:
    """Result returned by :class:`TemporalFormatInferer`."""

    status: DetectionStatus
    format_pattern: str | None
    confidence: float
    direction: TemporalDirection
    detected_cadence: timedelta | None
    first_timestamp: datetime | None
    last_timestamp: datetime | None
    total_rows: int
    valid_timestamp_count: int
    invalid_timestamp_count: int
    invalid_rows: tuple[int, ...] = ()
    invalid_values: tuple[str, ...] = ()
    duplicate_count: int = 0
    duplicates: tuple[DuplicateTimestamp, ...] = ()
    missing_slot_count: int = 0
    missing_ranges: tuple[MissingRange, ...] = ()
    reversal_count: int = 0
    reversals: tuple[Reversal, ...] = ()
    temporal_coverage: float | None = None
    mixed_format: bool = False
    format_segments: tuple[FormatSegment, ...] = ()
    candidates: tuple[FormatCandidate, ...] = ()
    temporal_precision: str | None = None
    timezone: str | None = None
    timezone_awareness: TimezoneAwareness = TimezoneAwareness.UNKNOWN
    source_format_variants: tuple[str, ...] = ()
    implicit_midnight_count: int = 0
    implicit_midnight_rows: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class TemporalProfile:
    """Complete file-level temporal profile returned by :func:`analyze`."""

    timestamp_column: str
    temporal_columns: tuple[str, ...]
    status: DetectionStatus
    format_pattern: str | None
    confidence: float
    direction: TemporalDirection
    detected_cadence: timedelta | None
    first_timestamp: datetime | None
    last_timestamp: datetime | None
    total_rows: int
    valid_timestamp_count: int
    invalid_timestamp_count: int
    invalid_rows: tuple[int, ...] = ()
    invalid_values: tuple[str, ...] = ()
    duplicate_count: int = 0
    duplicates: tuple[DuplicateTimestamp, ...] = ()
    missing_slot_count: int = 0
    missing_ranges: tuple[MissingRange, ...] = ()
    reversal_count: int = 0
    reversals: tuple[Reversal, ...] = ()
    temporal_coverage: float | None = None
    mixed_format: bool = False
    format_segments: tuple[FormatSegment, ...] = ()
    candidates: tuple[FormatCandidate, ...] = ()
    temporal_precision: str | None = None
    timezone: str | None = None
    timezone_awareness: TimezoneAwareness = TimezoneAwareness.UNKNOWN
    source_encoding: str | None = None
    source_delimiter: str | None = None
    source_format_variants: tuple[str, ...] = ()
    implicit_midnight_count: int = 0
    implicit_midnight_rows: tuple[int, ...] = ()

    def to_dict(self) -> dict[str, object]:
        """Return a recursively JSON-compatible representation."""

        return _json_compatible(asdict(self))  # type: ignore[return-value]

    def to_json(self, *, indent: int | None = None) -> str:
        """Serialize the profile as JSON using :meth:`to_dict`."""

        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)

    def summary(self) -> str:
        """Return a concise human-readable report."""

        cadence = _format_timedelta(self.detected_cadence)
        coverage = (
            "unknown"
            if self.temporal_coverage is None
            else f"{self.temporal_coverage:.2%}"
        )
        return "\n".join(
            (
                "Chronex Temporal Profile",
                "",
                f"timestamp_column: {self.timestamp_column}",
                f"format_pattern: {self.format_pattern}",
                f"source_format_variants: {self.source_format_variants}",
                f"implicit_midnight_count: {self.implicit_midnight_count}",
                f"implicit_midnight_rows: {self.implicit_midnight_rows}",
                f"confidence: {self.confidence:.2%}",
                f"direction: {self.direction}",
                f"timezone_awareness: {self.timezone_awareness}",
                f"detected_cadence: {cadence}",
                f"total_rows: {self.total_rows}",
                f"duplicates: {self.duplicate_count}",
                f"missing_slots: {self.missing_slot_count}",
                f"temporal_coverage: {coverage}",
                f"status: {self.status}",
            )
        )

    def __str__(self) -> str:
        return self.summary()


def _format_timedelta(value: timedelta | None) -> str:
    if value is None:
        return "unknown"
    total_seconds = value.total_seconds()
    if total_seconds % 86_400 == 0:
        return f"{total_seconds / 86_400:g} days"
    if total_seconds % 3_600 == 0:
        return f"{total_seconds / 3_600:g} hours"
    if total_seconds % 60 == 0:
        return f"{total_seconds / 60:g} minutes"
    return f"{total_seconds:g} seconds"


def _json_compatible(value: object) -> object:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, StrEnum):
        return value.value
    if is_dataclass(value):
        return _json_compatible(asdict(value))
    if isinstance(value, dict):
        return {str(key): _json_compatible(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_compatible(item) for item in value]
    return value
