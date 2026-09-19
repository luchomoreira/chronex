"""Missing-slot and temporal-coverage calculations."""

from __future__ import annotations

from datetime import datetime, timedelta

from .cadence import _is_near_positive_multiple, _timedelta_to_microseconds
from .models import MissingRange, TemporalDirection


class GapDetector:
    def detect(
        self,
        timestamps: tuple[datetime, ...],
        cadence: timedelta | None,
        direction: TemporalDirection,
        unique_timestamp_count: int,
    ) -> tuple[int, tuple[MissingRange, ...], float | None]:
        if unique_timestamp_count == 0:
            return 0, (), None
        if cadence is None or cadence <= timedelta(0):
            return 0, (), None

        # Gap accounting is a post-inference quality operation.  A monotonic
        # view avoids turning the recovery after a reported reversal into a
        # false gap while the original order remains intact for inference.
        if direction == TemporalDirection.ASCENDING:
            gap_timestamps = tuple(sorted(set(timestamps)))
        elif direction == TemporalDirection.DESCENDING:
            gap_timestamps = tuple(sorted(set(timestamps), reverse=True))
        elif direction == TemporalDirection.UNORDERED:
            # Preserve source order for direction and reversal reporting, but use
            # an ordered unique view for gap accounting. Otherwise a timestamp
            # observed elsewhere in the unordered series can be counted missing.
            gap_timestamps = tuple(sorted(set(timestamps)))
        else:
            gap_timestamps = timestamps

        cadence_microseconds = _timedelta_to_microseconds(cadence)
        ranges: list[MissingRange] = []
        missing_slot_count = 0

        for previous, current in zip(gap_timestamps, gap_timestamps[1:]):
            delta = current - previous
            signed_microseconds = _timedelta_to_microseconds(delta)
            if signed_microseconds == 0:
                continue
            if direction == TemporalDirection.ASCENDING and signed_microseconds < 0:
                continue
            if direction == TemporalDirection.DESCENDING and signed_microseconds > 0:
                continue

            absolute_microseconds = abs(signed_microseconds)
            if not _is_near_positive_multiple(absolute_microseconds, cadence_microseconds):
                continue
            slots = round(absolute_microseconds / cadence_microseconds)
            if slots <= 1:
                continue

            missing = slots - 1
            step = cadence if signed_microseconds > 0 else -cadence
            ranges.append(
                MissingRange(
                    gap_start=previous + step,
                    gap_end=current - step,
                    gap_duration=abs(delta),
                    missing_slot_count=missing,
                )
            )
            missing_slot_count += missing

        expected = unique_timestamp_count + missing_slot_count
        coverage = unique_timestamp_count / expected if expected else 0.0
        return missing_slot_count, tuple(ranges), coverage
