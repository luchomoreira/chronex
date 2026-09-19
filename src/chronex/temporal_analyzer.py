"""Ordered temporal-series analysis independent from format parsing."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .cadence import CadenceDetector, validate_expected_cadence
from .duplicates import DuplicateDetector
from .gaps import GapDetector
from .models import (
    DuplicateTimestamp,
    MissingRange,
    Reversal,
    TemporalDirection,
    TimezoneAwareness,
)
from .temporal_utils import normalize_for_comparison, timezone_awareness


@dataclass(frozen=True, slots=True)
class TemporalAnalysis:
    direction: TemporalDirection
    monotonic_ratio: float
    detected_cadence: timedelta | None
    cadence_exact_ratio: float
    cadence_multiple_ratio: float
    first_timestamp: datetime | None
    last_timestamp: datetime | None
    duplicate_count: int
    duplicates: tuple[DuplicateTimestamp, ...]
    missing_slot_count: int
    missing_ranges: tuple[MissingRange, ...]
    reversal_count: int
    reversals: tuple[Reversal, ...]
    temporal_coverage: float | None
    timezone_awareness: TimezoneAwareness


class TemporalAnalyzer:
    """Analyze parsed values without changing their source order."""

    def __init__(
        self,
        cadence_detector: CadenceDetector | None = None,
        duplicate_detector: DuplicateDetector | None = None,
        gap_detector: GapDetector | None = None,
    ) -> None:
        self._cadence_detector = cadence_detector or CadenceDetector()
        self._duplicate_detector = duplicate_detector or DuplicateDetector()
        self._gap_detector = gap_detector or GapDetector()

    def analyze(
        self,
        parsed_timestamps: tuple[datetime | None, ...],
        expected_cadence: timedelta | None = None,
    ) -> TemporalAnalysis:
        validate_expected_cadence(expected_cadence)
        indexed = tuple(
            (row_number, timestamp)
            for row_number, timestamp in enumerate(parsed_timestamps, start=1)
            if timestamp is not None
        )
        timestamps = tuple(timestamp for _, timestamp in indexed)
        if not timestamps:
            return TemporalAnalysis(
                direction=TemporalDirection.UNKNOWN,
                monotonic_ratio=0.0,
                detected_cadence=expected_cadence,
                cadence_exact_ratio=0.0,
                cadence_multiple_ratio=0.0,
                first_timestamp=None,
                last_timestamp=None,
                duplicate_count=0,
                duplicates=(),
                missing_slot_count=0,
                missing_ranges=(),
                reversal_count=0,
                reversals=(),
                temporal_coverage=None,
                timezone_awareness=TimezoneAwareness.UNKNOWN,
            )

        awareness = timezone_awareness(timestamps)
        duplicate_count, duplicates = self._duplicate_detector.detect(indexed)
        comparison_timestamps = normalize_for_comparison(timestamps)
        if comparison_timestamps is None:
            return TemporalAnalysis(
                direction=TemporalDirection.UNKNOWN,
                monotonic_ratio=0.0,
                detected_cadence=None,
                cadence_exact_ratio=0.0,
                cadence_multiple_ratio=0.0,
                first_timestamp=timestamps[0],
                last_timestamp=timestamps[-1],
                duplicate_count=duplicate_count,
                duplicates=duplicates,
                missing_slot_count=0,
                missing_ranges=(),
                reversal_count=0,
                reversals=(),
                temporal_coverage=None,
                timezone_awareness=awareness,
            )

        direction, monotonic_ratio = self._detect_direction(comparison_timestamps)
        reversals = self._detect_reversals(
            indexed,
            comparison_timestamps,
            direction,
        )
        cadence = self._cadence_detector.detect(
            comparison_timestamps,
            direction,
            expected_cadence,
        )
        missing_count, missing_ranges, coverage = self._gap_detector.detect(
            comparison_timestamps,
            cadence.cadence,
            direction,
            len(set(comparison_timestamps)),
        )
        return TemporalAnalysis(
            direction=direction,
            monotonic_ratio=monotonic_ratio,
            detected_cadence=cadence.cadence,
            cadence_exact_ratio=cadence.exact_ratio,
            cadence_multiple_ratio=cadence.multiple_ratio,
            first_timestamp=timestamps[0],
            last_timestamp=timestamps[-1],
            duplicate_count=duplicate_count,
            duplicates=duplicates,
            missing_slot_count=missing_count,
            missing_ranges=missing_ranges,
            reversal_count=len(reversals),
            reversals=reversals,
            temporal_coverage=coverage,
            timezone_awareness=awareness,
        )

    @staticmethod
    def _detect_direction(
        timestamps: tuple[datetime, ...],
    ) -> tuple[TemporalDirection, float]:
        positive = 0
        negative = 0
        for previous, current in zip(timestamps, timestamps[1:]):
            if current > previous:
                positive += 1
            elif current < previous:
                negative += 1
        directional = positive + negative
        if directional == 0:
            return TemporalDirection.UNKNOWN, 1.0 if timestamps else 0.0
        dominant = max(positive, negative)
        ratio = dominant / directional
        if ratio < 0.6:
            return TemporalDirection.UNORDERED, ratio
        if positive > negative:
            return TemporalDirection.ASCENDING, ratio
        return TemporalDirection.DESCENDING, ratio

    @staticmethod
    def _detect_reversals(
        indexed_timestamps: tuple[tuple[int, datetime], ...],
        comparison_timestamps: tuple[datetime, ...],
        direction: TemporalDirection,
    ) -> tuple[Reversal, ...]:
        comparison_direction = direction
        if direction == TemporalDirection.UNORDERED:
            if comparison_timestamps[-1] > comparison_timestamps[0]:
                comparison_direction = TemporalDirection.ASCENDING
            elif comparison_timestamps[-1] < comparison_timestamps[0]:
                comparison_direction = TemporalDirection.DESCENDING
            else:
                first_delta = next(
                    (
                        1 if current > previous else -1
                        for previous, current in zip(
                            comparison_timestamps, comparison_timestamps[1:]
                        )
                        if current != previous
                    ),
                    0,
                )
                if first_delta == 0:
                    return ()
                comparison_direction = (
                    TemporalDirection.ASCENDING
                    if first_delta > 0
                    else TemporalDirection.DESCENDING
                )
        elif direction not in {
            TemporalDirection.ASCENDING,
            TemporalDirection.DESCENDING,
        }:
            return ()
        reversals: list[Reversal] = []
        for ((_, previous), (row_number, current)), (
            comparable_previous,
            comparable_current,
        ) in zip(
            zip(indexed_timestamps, indexed_timestamps[1:]),
            zip(comparison_timestamps, comparison_timestamps[1:]),
        ):
            is_reversal = (
                comparison_direction == TemporalDirection.ASCENDING
                and comparable_current < comparable_previous
            ) or (
                comparison_direction == TemporalDirection.DESCENDING
                and comparable_current > comparable_previous
            )
            if is_reversal:
                reversals.append(
                    Reversal(
                        row_number=row_number,
                        previous_timestamp=previous,
                        timestamp=current,
                    )
                )
        return tuple(reversals)
