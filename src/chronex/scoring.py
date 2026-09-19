"""Explainable candidate scoring."""

from __future__ import annotations

from dataclasses import dataclass
from math import log10

from .models import FormatCandidate
from .parser import ParsedCandidate
from .temporal_analyzer import TemporalAnalysis


@dataclass(frozen=True, slots=True)
class ScoredCandidate:
    parsed: ParsedCandidate
    analysis: TemporalAnalysis
    metrics: FormatCandidate


class CandidateScorer:
    """Combine independent quality signals and penalize costly explanations."""

    def score(
        self,
        parsed: ParsedCandidate,
        analysis: TemporalAnalysis,
        deterministic_evidence: float,
    ) -> ScoredCandidate:
        missing_penalty = min(
            0.35,
            log10(analysis.missing_slot_count + 1) * 0.07,
        )
        transition_count = max(parsed.valid_count - 1, 1)
        reversal_penalty = min(
            0.10,
            analysis.reversal_count / transition_count * 0.10,
        )
        weighted_quality = (
            0.42 * parsed.parse_ratio
            + 0.08 * parsed.row_coverage
            + 0.14 * analysis.monotonic_ratio
            + 0.13 * analysis.cadence_exact_ratio
            + 0.05 * analysis.cadence_multiple_ratio
            + 0.05 * deterministic_evidence
        )
        available_weight = 0.87
        if analysis.temporal_coverage is not None:
            weighted_quality += 0.13 * analysis.temporal_coverage
            available_weight += 0.13
        raw_score = (
            weighted_quality / available_weight
            - missing_penalty
            - reversal_penalty
        )
        metrics = FormatCandidate(
            format_pattern=parsed.spec.pattern,
            parse_ratio=parsed.parse_ratio,
            valid_count=parsed.valid_count,
            invalid_count=len(parsed.parsed_timestamps) - parsed.valid_count,
            row_coverage=parsed.row_coverage,
            monotonic_ratio=analysis.monotonic_ratio,
            cadence_exact_ratio=analysis.cadence_exact_ratio,
            cadence_multiple_ratio=analysis.cadence_multiple_ratio,
            temporal_coverage=analysis.temporal_coverage,
            estimated_missing_slots=analysis.missing_slot_count,
            duplicate_count=analysis.duplicate_count,
            reversal_count=analysis.reversal_count,
            deterministic_evidence=deterministic_evidence,
            score=max(0.0, min(1.0, raw_score)),
        )
        return ScoredCandidate(parsed=parsed, analysis=analysis, metrics=metrics)
