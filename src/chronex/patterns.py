"""Extensible generation and structural pruning of datetime patterns."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable


DATE_ORDERS: dict[str, tuple[str, str, str]] = {
    "YMD": ("%Y", "%m", "%d"),
    "YDM": ("%Y", "%d", "%m"),
    "DMY": ("%d", "%m", "%Y"),
    "MDY": ("%m", "%d", "%Y"),
}
DATE_SEPARATORS = ("-", "/")
DATETIME_SEPARATORS = (" ", "T")
TIME_FORMATS: dict[str, str] = {
    "%H:%M:%S": r"\d{1,2}:\d{2}:\d{2}",
    "%H:%M": r"\d{1,2}:\d{2}",
    "%I:%M:%S %p": r"\d{1,2}:\d{2}:\d{2}\s+(?:AM|PM)",
    "%I:%M %p": r"\d{1,2}:\d{2}\s+(?:AM|PM)",
}
TOKEN_REGEX = {
    "%Y": r"\d{4}",
    "%m": r"\d{1,2}",
    "%d": r"\d{1,2}",
}
TIMEZONE_REGEX = r"(?:Z|[+-]\d{2}:?\d{2})"


@dataclass(frozen=True, slots=True)
class PatternSpec:
    """One exact candidate and its cheap structural matcher."""

    pattern: str
    date_order: str
    date_separator: str
    datetime_separator: str | None
    time_format: str | None
    has_timezone: bool
    regex: re.Pattern[str]

    @property
    def temporal_precision(self) -> str:
        if self.time_format is None:
            return "day"
        if "%S" in self.time_format:
            return "second"
        return "minute"

    def structurally_matches(self, value: str) -> bool:
        return self.regex.fullmatch(value.strip()) is not None

    def deterministic_evidence(self, values: Iterable[str]) -> float:
        """Measure evidence where a day exceeds the mathematical month range."""

        tokens = DATE_ORDERS[self.date_order]
        day_index = tokens.index("%d")
        month_index = tokens.index("%m")
        decisive = 0
        compatible = 0
        splitter = re.compile(re.escape(self.date_separator))
        for raw_value in values:
            value = raw_value.strip()
            if not self.structurally_matches(value):
                continue
            date_part = value
            if self.datetime_separator is not None:
                date_part = value.split(self.datetime_separator, 1)[0]
            parts = splitter.split(date_part)
            if len(parts) != 3:
                continue
            compatible += 1
            try:
                day_value = int(parts[day_index])
                month_value = int(parts[month_index])
            except ValueError:
                continue
            if day_value > 12 and month_value <= 12:
                decisive += 1
        if compatible == 0:
            return 0.0
        return min(1.0, decisive / compatible * 4.0)


class PatternGenerator:
    """Generate a catalog from orthogonal date/time components."""

    def __init__(
        self,
        date_orders: dict[str, tuple[str, str, str]] | None = None,
        date_separators: tuple[str, ...] = DATE_SEPARATORS,
        datetime_separators: tuple[str, ...] = DATETIME_SEPARATORS,
        time_formats: dict[str, str] | None = None,
    ) -> None:
        self._date_orders = date_orders or DATE_ORDERS
        self._date_separators = date_separators
        self._datetime_separators = datetime_separators
        self._time_formats = time_formats or TIME_FORMATS
        self._catalog = self._generate_catalog()

    @property
    def catalog(self) -> tuple[PatternSpec, ...]:
        return self._catalog

    def compatible_candidates(self, values: Iterable[str]) -> tuple[PatternSpec, ...]:
        """Return the union of candidates compatible with observed structures."""

        nonempty_values = tuple(value.strip() for value in values if value.strip())
        if not nonempty_values:
            return ()
        return tuple(
            spec
            for spec in self._catalog
            if any(spec.structurally_matches(value) for value in nonempty_values)
        )

    def _generate_catalog(self) -> tuple[PatternSpec, ...]:
        catalog: list[PatternSpec] = []
        for order_name, tokens in self._date_orders.items():
            for date_separator in self._date_separators:
                date_pattern = date_separator.join(tokens)
                date_regex = re.escape(date_separator).join(TOKEN_REGEX[token] for token in tokens)
                catalog.append(
                    self._build_spec(
                        date_pattern,
                        date_regex,
                        order_name,
                        date_separator,
                        None,
                        None,
                        False,
                    )
                )
                for datetime_separator in self._datetime_separators:
                    for time_format, time_regex in self._time_formats.items():
                        pattern = date_pattern + datetime_separator + time_format
                        regex = date_regex + re.escape(datetime_separator) + time_regex
                        catalog.append(
                            self._build_spec(
                                pattern,
                                regex,
                                order_name,
                                date_separator,
                                datetime_separator,
                                time_format,
                                False,
                            )
                        )
                        if time_format in {"%H:%M:%S", "%H:%M"}:
                            catalog.append(
                                self._build_spec(
                                    pattern + "%z",
                                    regex + TIMEZONE_REGEX,
                                    order_name,
                                    date_separator,
                                    datetime_separator,
                                    time_format,
                                    True,
                                )
                            )
        return tuple(catalog)

    @staticmethod
    def _build_spec(
        pattern: str,
        regex: str,
        date_order: str,
        date_separator: str,
        datetime_separator: str | None,
        time_format: str | None,
        has_timezone: bool,
    ) -> PatternSpec:
        return PatternSpec(
            pattern=pattern,
            date_order=date_order,
            date_separator=date_separator,
            datetime_separator=datetime_separator,
            time_format=time_format,
            has_timezone=has_timezone,
            regex=re.compile(regex, re.IGNORECASE),
        )

