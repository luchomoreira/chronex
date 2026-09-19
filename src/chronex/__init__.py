"""Chronex public API."""

from .api import analyze, uses_format
from .exceptions import (
    AmbiguousDateFormatError,
    ChronexError,
    FileInspectionError,
    FileNotSupportedError,
    NoMatchingDateFormatError,
    NoTemporalColumnFoundError,
    TimestampColumnAmbiguousError,
    TimestampColumnNotFoundError,
)
from .inference import TemporalFormatInferer
from .policy import InferencePolicy
from .models import (
    DetectionResult,
    DetectionStatus,
    DuplicateTimestamp,
    FormatCandidate,
    FormatSegment,
    MissingRange,
    Reversal,
    TemporalDirection,
    TemporalProfile,
    TimezoneAwareness,
)

__all__ = [
    "AmbiguousDateFormatError",
    "ChronexError",
    "DetectionResult",
    "DetectionStatus",
    "DuplicateTimestamp",
    "FileInspectionError",
    "FileNotSupportedError",
    "FormatCandidate",
    "FormatSegment",
    "InferencePolicy",
    "MissingRange",
    "NoMatchingDateFormatError",
    "NoTemporalColumnFoundError",
    "Reversal",
    "TemporalDirection",
    "TemporalFormatInferer",
    "TemporalProfile",
    "TimestampColumnAmbiguousError",
    "TimestampColumnNotFoundError",
    "TimezoneAwareness",
    "analyze",
    "uses_format",
]

__version__ = "0.1.0"
