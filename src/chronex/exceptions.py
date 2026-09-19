"""Chronex exception hierarchy."""


class ChronexError(Exception):
    """Base class for all public Chronex errors."""


class FileNotSupportedError(ChronexError):
    """Raised when an input file type is not supported."""


class FileInspectionError(ChronexError):
    """Raised when a supported file cannot be decoded or inspected."""


class TimestampColumnNotFoundError(ChronexError):
    """Raised when an explicitly requested timestamp column does not exist."""


class TimestampColumnAmbiguousError(ChronexError):
    """Raised when multiple columns are indistinguishable as the primary axis."""


class NoTemporalColumnFoundError(ChronexError):
    """Raised when no column contains credible temporal evidence."""


class AmbiguousDateFormatError(ChronexError):
    """Available to strict consumers that reject ambiguous date formats."""


class NoMatchingDateFormatError(ChronexError):
    """Available to strict consumers that require a matching date format."""

