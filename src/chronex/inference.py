"""Conservative full-series temporal format inference."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
import logging
from typing import Iterable

from .cadence import validate_expected_cadence
from .mixed_formats import MixedFormatDetector
from .models import (
    DetectionResult,
    DetectionStatus,
    FormatSegment,
    TemporalDirection,
    TimezoneAwareness,
)
from .parser import CandidateParser
from .patterns import PatternGenerator
from .policy import DEFAULT_INFERENCE_POLICY, InferencePolicy
from .scoring import CandidateScorer, ScoredCandidate
from .temporal_analyzer import TemporalAnalysis, TemporalAnalyzer
from .temporal_utils import timezone_awareness


LOGGER = logging.getLogger(__name__)


class TemporalFormatInferer:
    """Infer the exact format that best explains an ordered complete series."""

    def __init__(
        self,
        pattern_generator: PatternGenerator | None = None,
        candidate_parser: CandidateParser | None = None,
        temporal_analyzer: TemporalAnalyzer | None = None,
        candidate_scorer: CandidateScorer | None = None,
        mixed_format_detector: MixedFormatDetector | None = None,
        *,
        inference_policy: InferencePolicy | None = None,
        minimum_parse_ratio: float | None = None,
    ) -> None:
        self._pattern_generator = pattern_generator or PatternGenerator()
        self._candidate_parser = candidate_parser or CandidateParser()
        self._temporal_analyzer = temporal_analyzer or TemporalAnalyzer()
        self._candidate_scorer = candidate_scorer or CandidateScorer()
        self._mixed_format_detector = mixed_format_detector or MixedFormatDetector()
        policy = inference_policy or DEFAULT_INFERENCE_POLICY
        if minimum_parse_ratio is not None:
            policy = replace(policy, minimum_parse_ratio=minimum_parse_ratio)
        self._policy = policy

    def detect(
        self,
        timestamps: Iterable[object],
        *,
        expected_cadence: timedelta | None = None,
    ) -> DetectionResult:
        validate_expected_cadence(expected_cadence)
        values = tuple("" if value is None else str(value) for value in timestamps)
        specs = self._pattern_generator.compatible_candidates(values)
        LOGGER.debug("Structural filtering retained %d candidates", len(specs))
        if not specs:
            return self._empty_result(values)

        scored: list[ScoredCandidate] = []
        for spec in specs:
            parsed = self._candidate_parser.parse(values, spec)
            analysis = self._temporal_analyzer.analyze(
                parsed.parsed_timestamps,
                expected_cadence,
            )
            evidence = spec.deterministic_evidence(values)
            scored.append(self._candidate_scorer.score(parsed, analysis, evidence))
        scored.sort(key=lambda item: item.metrics.score, reverse=True)
        candidates = tuple(scored)

        if not candidates or candidates[0].parsed.valid_count == 0:
            return self._no_match_result(values, candidates)

        mixed = self._mixed_format_detector.detect(values, candidates)
        mixed_valid_count = len(values) - len(mixed.invalid_rows)
        mixed_parse_ratio = mixed_valid_count / len(values) if values else 0.0
        if mixed.is_mixed and mixed_parse_ratio >= self._policy.minimum_parse_ratio:
            analysis = self._temporal_analyzer.analyze(
                mixed.parsed_timestamps,
                expected_cadence,
            )
            confidence = min(0.95, mixed_parse_ratio * 0.85)
            return self._build_result(
                status=DetectionStatus.MIXED_FORMAT,
                format_pattern=None,
                confidence=confidence,
                analysis=analysis,
                total_rows=len(values),
                valid_count=mixed_valid_count,
                invalid_rows=mixed.invalid_rows,
                invalid_values=mixed.invalid_values,
                candidates=candidates,
                mixed_format=True,
                format_segments=mixed.format_segments,
                precision=self._mixed_precision(mixed.formats_used, candidates),
                timezone=self._timezone(mixed.parsed_timestamps),
                source_format_variants=mixed.formats_used,
                implicit_midnight_rows=mixed.implicit_midnight_rows,
            )

        winner = candidates[0]
        if not self._has_minimum_evidence(winner):
            return self._insufficient_evidence_result(values, candidates, winner)

        runner_up = self._credible_runner_up(candidates)
        margin = (
            winner.metrics.score - runner_up.metrics.score
            if runner_up is not None
            else winner.metrics.score
        )
        ambiguous = self._is_ambiguous(winner, runner_up, margin)
        status = DetectionStatus.AMBIGUOUS if ambiguous else DetectionStatus.DETECTED
        confidence = self._confidence(winner, runner_up, margin, ambiguous)
        return self._build_result(
            status=status,
            format_pattern=None if ambiguous else winner.parsed.spec.pattern,
            confidence=confidence,
            analysis=winner.analysis,
            total_rows=len(values),
            valid_count=winner.parsed.valid_count,
            invalid_rows=winner.parsed.invalid_rows,
            invalid_values=winner.parsed.invalid_values,
            candidates=candidates,
            mixed_format=False,
            format_segments=(),
            precision=winner.parsed.spec.temporal_precision,
            timezone=self._timezone(winner.parsed.parsed_timestamps),
            source_format_variants=(winner.parsed.spec.pattern,)
            if status == DetectionStatus.DETECTED
            else (),
            implicit_midnight_rows=(),
        )

    def _credible_runner_up(
        self,
        candidates: tuple[ScoredCandidate, ...],
    ) -> ScoredCandidate | None:
        return next(
            (
                candidate
                for candidate in candidates[1:]
                if self._has_minimum_parse_evidence(candidate)
            ),
            None,
        )

    def _is_ambiguous(
        self,
        winner: ScoredCandidate,
        runner_up: ScoredCandidate | None,
        margin: float,
    ) -> bool:
        if runner_up is None:
            return False
        similar_parse = abs(
            winner.metrics.parse_ratio - runner_up.metrics.parse_ratio
        ) <= 0.05
        competing_semantics = (
            winner.parsed.spec.date_order != runner_up.parsed.spec.date_order
        )
        return (
            competing_semantics
            and similar_parse
            and margin < self._policy.minimum_score_separation
        )

    def _has_minimum_evidence(self, candidate: ScoredCandidate) -> bool:
        return (
            self._has_minimum_parse_evidence(candidate)
            and candidate.metrics.score >= self._policy.minimum_candidate_score
        )

    def _has_minimum_parse_evidence(self, candidate: ScoredCandidate) -> bool:
        return (
            candidate.metrics.parse_ratio >= self._policy.minimum_parse_ratio
            and candidate.metrics.row_coverage >= self._policy.minimum_parse_ratio
        )

    def _confidence(
        self,
        winner: ScoredCandidate,
        runner_up: ScoredCandidate | None,
        margin: float,
        ambiguous: bool,
    ) -> float:
        metrics = winner.metrics
        weighted_quality = (
            0.45 * metrics.parse_ratio
            + 0.15 * metrics.row_coverage
            + 0.15 * metrics.monotonic_ratio
            + 0.10 * metrics.cadence_exact_ratio
            + 0.05 * metrics.deterministic_evidence
        )
        available_weight = 0.90
        if metrics.temporal_coverage is not None:
            weighted_quality += 0.10 * metrics.temporal_coverage
            available_weight += 0.10
        quality = weighted_quality / available_weight
        if ambiguous:
            residual_separation = max(
                0.0,
                margin / self._policy.minimum_score_separation,
            )
            return max(0.0, min(0.49, quality * (0.20 + 0.29 * residual_separation)))
        separation = 1.0 if runner_up is None else min(1.0, max(0.0, margin) / 0.25)
        return max(0.0, min(1.0, quality * (0.55 + 0.45 * separation)))

    @staticmethod
    def _build_result(
        *,
        status: DetectionStatus,
        format_pattern: str | None,
        confidence: float,
        analysis: TemporalAnalysis,
        total_rows: int,
        valid_count: int,
        invalid_rows: tuple[int, ...],
        invalid_values: tuple[str, ...],
        candidates: tuple[ScoredCandidate, ...],
        mixed_format: bool,
        format_segments: tuple[FormatSegment, ...],
        precision: str | None,
        timezone: str | None,
        source_format_variants: tuple[str, ...],
        implicit_midnight_rows: tuple[int, ...],
    ) -> DetectionResult:
        return DetectionResult(
            status=status,
            format_pattern=format_pattern,
            confidence=confidence,
            direction=analysis.direction,
            detected_cadence=analysis.detected_cadence,
            first_timestamp=analysis.first_timestamp,
            last_timestamp=analysis.last_timestamp,
            total_rows=total_rows,
            valid_timestamp_count=valid_count,
            invalid_timestamp_count=total_rows - valid_count,
            invalid_rows=invalid_rows,
            invalid_values=invalid_values,
            duplicate_count=analysis.duplicate_count,
            duplicates=analysis.duplicates,
            missing_slot_count=analysis.missing_slot_count,
            missing_ranges=analysis.missing_ranges,
            reversal_count=analysis.reversal_count,
            reversals=analysis.reversals,
            temporal_coverage=analysis.temporal_coverage,
            mixed_format=mixed_format,
            format_segments=format_segments,
            candidates=tuple(item.metrics for item in candidates),
            temporal_precision=precision,
            timezone=timezone,
            timezone_awareness=analysis.timezone_awareness,
            source_format_variants=source_format_variants,
            implicit_midnight_count=len(implicit_midnight_rows),
            implicit_midnight_rows=implicit_midnight_rows,
        )

    def _empty_result(self, values: tuple[str, ...]) -> DetectionResult:
        return DetectionResult(
            status=DetectionStatus.NO_MATCH,
            format_pattern=None,
            confidence=0.0,
            direction=TemporalDirection.UNKNOWN,
            detected_cadence=None,
            first_timestamp=None,
            last_timestamp=None,
            total_rows=len(values),
            valid_timestamp_count=0,
            invalid_timestamp_count=len(values),
            invalid_rows=tuple(range(1, len(values) + 1)),
            invalid_values=values,
        )

    def _no_match_result(
        self,
        values: tuple[str, ...],
        candidates: tuple[ScoredCandidate, ...],
    ) -> DetectionResult:
        result = self._empty_result(values)
        return replace(
            result,
            candidates=tuple(item.metrics for item in candidates),
        )

    def _insufficient_evidence_result(
        self,
        values: tuple[str, ...],
        candidates: tuple[ScoredCandidate, ...],
        winner: ScoredCandidate,
    ) -> DetectionResult:
        """Preserve diagnostics while refusing a conclusive format claim."""

        return self._build_result(
            status=DetectionStatus.NO_MATCH,
            format_pattern=None,
            confidence=0.0,
            analysis=winner.analysis,
            total_rows=len(values),
            valid_count=winner.parsed.valid_count,
            invalid_rows=winner.parsed.invalid_rows,
            invalid_values=winner.parsed.invalid_values,
            candidates=candidates,
            mixed_format=False,
            format_segments=(),
            precision=winner.parsed.spec.temporal_precision,
            timezone=self._timezone(winner.parsed.parsed_timestamps),
            source_format_variants=(),
            implicit_midnight_rows=(),
        )

    @staticmethod
    def _timezone(parsed: tuple[datetime | None, ...]) -> str | None:
        present = tuple(value for value in parsed if value is not None)
        awareness = timezone_awareness(present)
        if awareness == TimezoneAwareness.MIXED_AWARENESS:
            return "mixed"
        zones = {
            str(value.tzinfo)
            for value in present
            if value.tzinfo is not None
        }
        if not zones:
            return None
        if len(zones) == 1:
            return next(iter(zones))
        return "mixed"

    @staticmethod
    def _mixed_precision(
        formats_used: tuple[str, ...],
        candidates: tuple[ScoredCandidate, ...],
    ) -> str | None:
        precisions = {
            item.parsed.spec.temporal_precision
            for item in candidates
            if item.parsed.spec.pattern in formats_used
        }
        if len(precisions) == 1:
            return next(iter(precisions))
        return "mixed" if precisions else None
