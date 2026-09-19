"""Robust cadence inference from ordered datetime deltas."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import reduce
from math import gcd

from .models import TemporalDirection


@dataclass(frozen=True, slots=True)
class CadenceResult:
    cadence: timedelta | None
    exact_ratio: float
    multiple_ratio: float


class CadenceDetector:
    """Infer a base cadence while ignoring duplicates and reversals."""

    def detect(
        self,
        timestamps: tuple[datetime, ...],
        direction: TemporalDirection,
        expected_cadence: timedelta | None = None,
    ) -> CadenceResult:
        validate_expected_cadence(expected_cadence)
        delta_microseconds = self._directional_delta_microseconds(timestamps, direction)
        if not delta_microseconds:
            return CadenceResult(expected_cadence, 0.0, 0.0)

        if expected_cadence is not None:
            cadence_microseconds = _timedelta_to_microseconds(expected_cadence)
        else:
            cadence_microseconds = self._infer_microseconds(delta_microseconds)

        exact_count = sum(delta == cadence_microseconds for delta in delta_microseconds)
        multiple_count = sum(
            _is_near_positive_multiple(delta, cadence_microseconds)
            for delta in delta_microseconds
        )
        count = len(delta_microseconds)
        return CadenceResult(
            cadence=timedelta(microseconds=cadence_microseconds),
            exact_ratio=exact_count / count,
            multiple_ratio=multiple_count / count,
        )

    @staticmethod
    def _directional_delta_microseconds(
        timestamps: tuple[datetime, ...],
        direction: TemporalDirection,
    ) -> list[int]:
        deltas: list[int] = []
        for previous, current in zip(timestamps, timestamps[1:]):
            signed = _timedelta_to_microseconds(current - previous)
            if signed == 0:
                continue
            if direction == TemporalDirection.ASCENDING and signed < 0:
                continue
            if direction == TemporalDirection.DESCENDING and signed > 0:
                continue
            deltas.append(abs(signed))
        return deltas

    @staticmethod
    def _infer_microseconds(deltas: list[int]) -> int:
        frequencies = Counter(deltas)
        mode, mode_count = frequencies.most_common(1)[0]
        if mode_count >= 2 and mode_count / len(deltas) >= 0.5:
            return mode

        common_divisor = reduce(gcd, deltas)
        smallest = min(deltas)
        if common_divisor > 0 and common_divisor / smallest >= 0.01:
            return common_divisor

        # A tiny GCD usually represents jitter rather than the process cadence.
        ordered = sorted(deltas)
        return ordered[(len(ordered) - 1) // 2]


def validate_expected_cadence(expected_cadence: timedelta | None) -> None:
    """Reject a non-positive expected cadence before any analysis early return."""

    if expected_cadence is not None and expected_cadence <= timedelta(0):
        raise ValueError("expected_cadence must be greater than zero")


def _timedelta_to_microseconds(value: timedelta) -> int:
    return (
        value.days * 86_400_000_000
        + value.seconds * 1_000_000
        + value.microseconds
    )


def _is_near_positive_multiple(delta: int, cadence: int) -> bool:
    if cadence <= 0:
        return False
    quotient = delta / cadence
    nearest = round(quotient)
    return nearest >= 1 and abs(quotient - nearest) <= 1e-6
