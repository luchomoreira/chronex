"""Central inference thresholds for Chronex detection decisions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class InferencePolicy:
    """Minimum evidence required for a conclusive format detection.

    The default remains useful for diagnostic datasets containing an isolated
    invalid value, while rejecting sparse accidental matches. Validation is a
    separate concern and is strict by default in :func:`chronex.uses_format`.
    """

    minimum_parse_ratio: float = 2 / 3
    minimum_candidate_score: float = 0.65
    minimum_score_separation: float = 0.08

    def __post_init__(self) -> None:
        for name, value in (
            ("minimum_parse_ratio", self.minimum_parse_ratio),
            ("minimum_candidate_score", self.minimum_candidate_score),
            ("minimum_score_separation", self.minimum_score_separation),
        ):
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be between 0.0 and 1.0")


DEFAULT_INFERENCE_POLICY = InferencePolicy()
