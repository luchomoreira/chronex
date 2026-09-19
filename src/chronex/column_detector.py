"""Evidence-based detection of temporal columns and the primary axis."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re
import unicodedata

from .exceptions import (
    NoTemporalColumnFoundError,
    TimestampColumnAmbiguousError,
    TimestampColumnNotFoundError,
)
from .file_inspector import TabularData, TabularSample
from .inference import TemporalFormatInferer
from .models import DetectionResult, DetectionStatus
from .patterns import PatternGenerator


MAX_DISCOVERY_CANDIDATES = 3


@dataclass(frozen=True, slots=True)
class ColumnEvaluation:
    column_name: str
    header_score: float
    date_likeness_score: float
    parse_ratio: float
    monotonic_ratio: float
    cadence_consistency: float
    row_coverage: float
    timestamp_column_score: float
    detection_result: DetectionResult


@dataclass(frozen=True, slots=True)
class ColumnDetection:
    primary: ColumnEvaluation
    temporal_columns: tuple[str, ...]
    evaluations: tuple[ColumnEvaluation, ...]


@dataclass(frozen=True, slots=True)
class ColumnCandidateRanking:
    """Cheap sample evidence used to choose full-analysis finalists."""

    column_name: str
    header_score: float
    date_likeness_score: float
    parse_ratio: float
    row_coverage: float
    granularity_score: float
    valid_count: int
    timestamp_column_score: float


class TimestampColumnDetector:
    """Combine header semantics with verified content behavior."""

    def __init__(
        self,
        inferer: TemporalFormatInferer | None = None,
        pattern_generator: PatternGenerator | None = None,
    ) -> None:
        self._inferer = inferer or TemporalFormatInferer()
        self._pattern_generator = pattern_generator or PatternGenerator()

    def detect(
        self,
        data: TabularData,
        timestamp_column: str | None = None,
        *,
        discover_other_temporal_columns: bool = False,
    ) -> ColumnDetection:
        if timestamp_column is not None:
            if timestamp_column not in data.columns:
                available = ", ".join(data.headers)
                raise TimestampColumnNotFoundError(
                    f"Timestamp column {timestamp_column!r} was not found. "
                    f"Available columns: {available}"
                )
            selected = self._evaluate(timestamp_column, data.columns[timestamp_column])
            other_evaluations = (
                tuple(
                    self._evaluate(header, data.columns[header])
                    for header in data.headers
                    if header != timestamp_column and header in data.columns
                )
                if discover_other_temporal_columns
                else ()
            )
            all_evaluations = (selected, *other_evaluations)
            temporal_columns = (
                timestamp_column,
                *tuple(
                    item.column_name
                    for item in other_evaluations
                    if self._is_temporal(item)
                ),
            )
            return ColumnDetection(selected, temporal_columns, all_evaluations)

        evaluations = tuple(
            self._evaluate(header, data.columns[header])
            for header in data.headers
            if header in data.columns
        )
        credible = tuple(item for item in evaluations if self._is_temporal(item))
        if not credible:
            diagnostic = tuple(
                item
                for item in evaluations
                if item.header_score >= 0.75
                and item.date_likeness_score > 0.0
                and item.detection_result.candidates
                and item.detection_result.candidates[0].valid_count > 0
            )
            if diagnostic:
                primary = max(
                    diagnostic,
                    key=lambda item: item.timestamp_column_score,
                )
                return ColumnDetection(
                    primary=primary,
                    temporal_columns=(primary.column_name,),
                    evaluations=evaluations,
                )
            raise NoTemporalColumnFoundError(
                "No column contains sufficient temporal structure and parse evidence"
            )

        ordered = sorted(
            credible,
            key=lambda item: item.timestamp_column_score,
            reverse=True,
        )
        if len(ordered) > 1 and self._columns_are_ambiguous(ordered[0], ordered[1]):
            raise TimestampColumnAmbiguousError(
                "Multiple columns are equally credible temporal axes: "
                f"{ordered[0].column_name!r}, {ordered[1].column_name!r}"
            )
        return ColumnDetection(
            primary=ordered[0],
            temporal_columns=tuple(item.column_name for item in ordered),
            evaluations=evaluations,
        )

    def rank_candidates(
        self,
        sample: TabularSample,
        *,
        maximum_candidates: int = MAX_DISCOVERY_CANDIDATES,
    ) -> tuple[ColumnCandidateRanking, ...]:
        """Rank at most ``maximum_candidates`` without full temporal inference."""

        if maximum_candidates <= 0:
            raise ValueError("maximum_candidates must be greater than zero")

        rankings = tuple(
            self._rank_candidate(header, sample.columns[header])
            for header in sample.headers
            if header in sample.columns
        )
        credible = tuple(
            item for item in rankings if self._is_discovery_candidate(item)
        )
        if credible:
            eligible = credible
        else:
            eligible = tuple(
                item
                for item in rankings
                if item.header_score >= 0.75
                and item.date_likeness_score > 0.0
                and item.valid_count > 0
            )
        if not eligible:
            raise NoTemporalColumnFoundError(
                "No column sample contains sufficient temporal structure and parse evidence"
            )

        ordered = sorted(
            eligible,
            key=lambda item: item.timestamp_column_score,
            reverse=True,
        )
        return tuple(ordered[:maximum_candidates])

    def _rank_candidate(
        self,
        column_name: str,
        values: tuple[str, ...],
    ) -> ColumnCandidateRanking:
        header_score = self._header_score(column_name)
        nonempty = tuple(value.strip() for value in values if value.strip())
        if not nonempty:
            return ColumnCandidateRanking(
                column_name=column_name,
                header_score=header_score,
                date_likeness_score=0.0,
                parse_ratio=0.0,
                row_coverage=0.0,
                granularity_score=0.0,
                valid_count=0,
                timestamp_column_score=0.0,
            )

        specs = self._pattern_generator.compatible_candidates(nonempty)
        structurally_matching = 0
        valid_count = 0
        has_datetime_value = False
        for value in nonempty:
            matching_specs = tuple(
                spec for spec in specs if spec.structurally_matches(value)
            )
            if not matching_specs:
                continue
            structurally_matching += 1
            for spec in matching_specs:
                try:
                    datetime.strptime(value, spec.pattern)
                except ValueError:
                    continue
                valid_count += 1
                has_datetime_value = has_datetime_value or spec.time_format is not None
                break

        date_likeness = structurally_matching / len(nonempty)
        parse_ratio = valid_count / len(nonempty)
        row_coverage = valid_count / len(values) if values else 0.0
        granularity = 1.0 if has_datetime_value else (0.65 if valid_count else 0.0)
        score = (
            0.25 * header_score
            + 0.25 * date_likeness
            + 0.25 * parse_ratio
            + 0.20 * row_coverage
            + 0.05 * granularity
        )
        return ColumnCandidateRanking(
            column_name=column_name,
            header_score=header_score,
            date_likeness_score=date_likeness,
            parse_ratio=parse_ratio,
            row_coverage=row_coverage,
            granularity_score=granularity,
            valid_count=valid_count,
            timestamp_column_score=score,
        )

    def _evaluate(self, column_name: str, values: tuple[str, ...]) -> ColumnEvaluation:
        header_score = self._header_score(column_name)
        date_likeness = self._date_likeness(values)
        result = self._inferer.detect(values)
        top = result.candidates[0] if result.candidates else None
        parse_ratio = (
            result.valid_timestamp_count / len(values)
            if result.status == DetectionStatus.MIXED_FORMAT and values
            else (top.parse_ratio if top else 0.0)
        )
        monotonic_ratio = top.monotonic_ratio if top else 0.0
        cadence_consistency = (
            max(top.cadence_exact_ratio, top.cadence_multiple_ratio) if top else 0.0
        )
        row_coverage = result.valid_timestamp_count / len(values) if values else 0.0
        granularity = 1.0 if result.temporal_precision in {"minute", "second"} else 0.65
        score = (
            0.22 * header_score
            + 0.28 * parse_ratio
            + 0.16 * row_coverage
            + 0.14 * monotonic_ratio
            + 0.14 * cadence_consistency
            + 0.06 * granularity
        )
        return ColumnEvaluation(
            column_name=column_name,
            header_score=header_score,
            date_likeness_score=date_likeness,
            parse_ratio=parse_ratio,
            monotonic_ratio=monotonic_ratio,
            cadence_consistency=cadence_consistency,
            row_coverage=row_coverage,
            timestamp_column_score=score,
            detection_result=result,
        )

    def _date_likeness(self, values: tuple[str, ...]) -> float:
        nonempty = tuple(value for value in values if value.strip())
        if not nonempty:
            return 0.0
        specs = self._pattern_generator.compatible_candidates(nonempty)
        matching = sum(
            any(spec.structurally_matches(value) for spec in specs)
            for value in nonempty
        )
        return matching / len(nonempty)

    @staticmethod
    def _header_score(header: str) -> float:
        normalized = _normalize_header(header)
        compact = normalized.replace(" ", "")
        tokens = set(normalized.split())
        if compact in {"timestamp", "datetime", "fechahora", "timestamp"}:
            return 1.0
        if compact in {"createdat", "updatedat", "alarmtime", "eventtime"}:
            return 0.65
        if tokens & {"timestamp", "datetime"}:
            return 1.0
        if compact in {"date", "fecha"} or tokens & {"date", "fecha"}:
            return 0.75
        if compact in {"time", "hora"} or tokens & {"time", "hora"}:
            return 0.45
        return 0.0

    @staticmethod
    def _is_temporal(evaluation: ColumnEvaluation) -> bool:
        return (
            evaluation.date_likeness_score >= 0.5
            and evaluation.row_coverage >= 0.5
            and evaluation.parse_ratio >= 0.5
        )

    @staticmethod
    def _is_discovery_candidate(evaluation: ColumnCandidateRanking) -> bool:
        return (
            evaluation.date_likeness_score >= 0.5
            and evaluation.row_coverage >= 0.5
            and evaluation.parse_ratio >= 0.5
        )

    @staticmethod
    def _columns_are_ambiguous(
        first: ColumnEvaluation,
        second: ColumnEvaluation,
    ) -> bool:
        return (
            abs(first.timestamp_column_score - second.timestamp_column_score) < 0.025
            and abs(first.header_score - second.header_score) < 0.1
        )


def _normalize_header(header: str) -> str:
    decomposed = unicodedata.normalize("NFKD", header)
    ascii_header = "".join(
        character
        for character in decomposed
        if not unicodedata.combining(character)
    )
    separated_camel = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", ascii_header)
    return re.sub(r"[^a-zA-Z0-9]+", " ", separated_camel).strip().lower()
