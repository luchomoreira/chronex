"""Safe timezone-awareness classification and temporal normalization."""

from __future__ import annotations

from datetime import datetime, timezone

from .models import TimezoneAwareness


def timezone_awareness(
    timestamps: tuple[datetime, ...],
) -> TimezoneAwareness:
    """Classify timestamps without assigning a timezone to naive values."""

    if not timestamps:
        return TimezoneAwareness.UNKNOWN
    aware_count = sum(_is_aware(value) for value in timestamps)
    if aware_count == 0:
        return TimezoneAwareness.ALL_NAIVE
    if aware_count == len(timestamps):
        return TimezoneAwareness.ALL_AWARE
    return TimezoneAwareness.MIXED_AWARENESS


def normalize_for_comparison(
    timestamps: tuple[datetime, ...],
) -> tuple[datetime, ...] | None:
    """Return safely comparable timestamps, or ``None`` for mixed awareness.

    Aware timestamps are converted to UTC, preserving absolute instants.
    Naive timestamps remain naive. Mixed values are never assigned an assumed
    timezone and therefore cannot be compared as one ordered sequence.
    """

    awareness = timezone_awareness(timestamps)
    if awareness == TimezoneAwareness.MIXED_AWARENESS:
        return None
    if awareness == TimezoneAwareness.ALL_AWARE:
        return tuple(value.astimezone(timezone.utc) for value in timestamps)
    return timestamps


def _is_aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None

