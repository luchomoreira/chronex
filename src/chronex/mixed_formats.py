"""Detection of format transitions within one column."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .models import FormatSegment
from .scoring import ScoredCandidate


@dataclass(frozen=True, slots=True)
class MixedFormatResult:
    is_mixed: bool
    parsed_timestamps: tuple[datetime | None, ...] = ()
    format_segments: tuple[FormatSegment, ...] = ()
    invalid_rows: tuple[int, ...] = ()
    invalid_values: tuple[str, ...] = ()
    formats_used: tuple[str, ...] = ()
    implicit_midnight_rows: tuple[int, ...] = ()


class MixedFormatDetector:
    """Find exact alternate-pattern evidence rather than hiding transitions."""

    def detect(
        self,
        values: tuple[str, ...],
        candidates: tuple[ScoredCandidate, ...],
    ) -> MixedFormatResult:
        usable = tuple(item for item in candidates if item.parsed.valid_count > 0)
        if len(usable) < 2 or not values:
            return MixedFormatResult(False)

        dominant = usable[0]
        alternate_rows = tuple(
            index
            for index in range(len(values))
            if dominant.parsed.parsed_timestamps[index] is None
            and any(
                item.parsed.parsed_timestamps[index] is not None
                for item in usable[1:]
            )
        )
        # One exact alternate row is meaningful when a dominant pattern is
        # already established. Garbage has no compatible alternate candidate
        # and therefore never reaches this branch.
        if not alternate_rows or dominant.parsed.valid_count < 2:
            return MixedFormatResult(False)

        chosen_patterns: list[str | None] = []
        combined: list[datetime | None] = []
        current_pattern: str | None = None

        for index in range(len(values)):
            valid_items = tuple(
                item
                for item in usable
                if item.parsed.parsed_timestamps[index] is not None
            )
            if not valid_items:
                chosen_patterns.append(None)
                combined.append(None)
                current_pattern = None
                continue

            current_item = next(
                (
                    item
                    for item in valid_items
                    if item.parsed.spec.pattern == current_pattern
                ),
                None,
            )
            if current_item is None:
                current_item = max(
                    valid_items,
                    key=lambda item: (
                        self._forward_run(item, index),
                        item.metrics.score,
                    ),
                )
            current_pattern = current_item.parsed.spec.pattern
            chosen_patterns.append(current_pattern)
            combined.append(current_item.parsed.parsed_timestamps[index])

        formats_used = tuple(dict.fromkeys(pattern for pattern in chosen_patterns if pattern))
        if len(formats_used) < 2:
            return MixedFormatResult(False)

        segments = self._segments(chosen_patterns)
        segment_patterns = {segment.format_pattern for segment in segments}
        if len(segment_patterns) < 2:
            return MixedFormatResult(False)

        invalid_rows = tuple(
            index + 1 for index, value in enumerate(combined) if value is None
        )
        specs_by_pattern = {
            item.parsed.spec.pattern: item.parsed.spec for item in usable
        }
        selected_specs = tuple(specs_by_pattern[pattern] for pattern in formats_used)
        mixes_date_only_and_time = (
            any(spec.time_format is None for spec in selected_specs)
            and any(spec.time_format is not None for spec in selected_specs)
        )
        implicit_midnight_rows = (
            tuple(
                row_number
                for row_number, pattern in enumerate(chosen_patterns, start=1)
                if pattern is not None
                and specs_by_pattern[pattern].time_format is None
            )
            if mixes_date_only_and_time
            else ()
        )
        return MixedFormatResult(
            is_mixed=True,
            parsed_timestamps=tuple(combined),
            format_segments=segments,
            invalid_rows=invalid_rows,
            invalid_values=tuple(values[index - 1] for index in invalid_rows),
            formats_used=formats_used,
            implicit_midnight_rows=implicit_midnight_rows,
        )

    @staticmethod
    def _forward_run(candidate: ScoredCandidate, start: int) -> int:
        run = 0
        for value in candidate.parsed.parsed_timestamps[start:]:
            if value is None:
                break
            run += 1
        return run

    @staticmethod
    def _segments(patterns: list[str | None]) -> tuple[FormatSegment, ...]:
        segments: list[FormatSegment] = []
        start: int | None = None
        current: str | None = None
        for row_number, pattern in enumerate(patterns, start=1):
            if pattern == current:
                continue
            if current is not None and start is not None:
                segments.append(FormatSegment(start, row_number - 1, current))
            current = pattern
            start = row_number if pattern is not None else None
        if current is not None and start is not None:
            segments.append(FormatSegment(start, len(patterns), current))
        return tuple(segments)
