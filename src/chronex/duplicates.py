"""Timestamp duplicate detection."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from .models import DuplicateTimestamp


class DuplicateDetector:
    def detect(
        self,
        indexed_timestamps: tuple[tuple[int, datetime], ...],
    ) -> tuple[int, tuple[DuplicateTimestamp, ...]]:
        rows_by_timestamp: dict[datetime, list[int]] = defaultdict(list)
        for row_number, timestamp in indexed_timestamps:
            rows_by_timestamp[timestamp].append(row_number)

        duplicate_groups = tuple(
            DuplicateTimestamp(
                timestamp=timestamp,
                row_numbers=tuple(row_numbers),
                occurrences=len(row_numbers),
            )
            for timestamp, row_numbers in rows_by_timestamp.items()
            if len(row_numbers) > 1
        )
        duplicate_count = sum(item.occurrences - 1 for item in duplicate_groups)
        return duplicate_count, duplicate_groups

