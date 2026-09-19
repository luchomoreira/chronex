"""Exact candidate parsing; this module performs no inference."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .patterns import PatternSpec


@dataclass(frozen=True, slots=True)
class ParsedCandidate:
    spec: PatternSpec
    parsed_timestamps: tuple[datetime | None, ...]
    valid_count: int
    invalid_rows: tuple[int, ...]
    invalid_values: tuple[str, ...]
    nonempty_count: int

    @property
    def parse_ratio(self) -> float:
        if self.nonempty_count == 0:
            return 0.0
        return self.valid_count / self.nonempty_count

    @property
    def row_coverage(self) -> float:
        if not self.parsed_timestamps:
            return 0.0
        return self.valid_count / len(self.parsed_timestamps)


class CandidateParser:
    """Parse every value with one exact candidate using calendar validation."""

    def parse(self, values: tuple[str, ...], spec: PatternSpec) -> ParsedCandidate:
        parsed: list[datetime | None] = []
        invalid_rows: list[int] = []
        invalid_values: list[str] = []
        nonempty_count = 0

        for row_number, raw_value in enumerate(values, start=1):
            value = raw_value.strip()
            if value:
                nonempty_count += 1
            try:
                parsed_value = datetime.strptime(value, spec.pattern) if value else None
            except ValueError:
                parsed_value = None
            if parsed_value is None:
                invalid_rows.append(row_number)
                invalid_values.append(raw_value)
            parsed.append(parsed_value)

        return ParsedCandidate(
            spec=spec,
            parsed_timestamps=tuple(parsed),
            valid_count=sum(value is not None for value in parsed),
            invalid_rows=tuple(invalid_rows),
            invalid_values=tuple(invalid_values),
            nonempty_count=nonempty_count,
        )
