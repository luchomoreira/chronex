"""Dependency-free CSV inspection and loading."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
import re

from .exceptions import FileInspectionError, FileNotSupportedError


SUPPORTED_DELIMITERS = (",", ";", "\t", "|")
ENCODING_CANDIDATES = ("utf-8-sig", "utf-8", "cp1252", "latin-1")
DISCOVERY_SAMPLE_SIZE = 64


@dataclass(frozen=True, slots=True)
class TabularData:
    headers: tuple[str, ...]
    columns: dict[str, tuple[str, ...]]
    row_count: int
    encoding: str
    delimiter: str


@dataclass(frozen=True, slots=True)
class TabularSample:
    """A bounded, deterministic prefix used only for column discovery."""

    headers: tuple[str, ...]
    columns: dict[str, tuple[str, ...]]
    sampled_row_count: int
    encoding: str
    delimiter: str


class FileInspector:
    """Inspect a CSV and retain either all or selected columns in memory."""

    def inspect(
        self,
        file_path: str | Path,
        *,
        selected_columns: tuple[str, ...] | None = None,
    ) -> TabularData:
        path = Path(file_path)
        if path.suffix.lower() != ".csv":
            raise FileNotSupportedError(
                f"Unsupported file type {path.suffix!r}; Chronex 0.1 supports CSV files"
            )
        if not path.is_file():
            raise FileInspectionError(f"CSV file does not exist: {path}")

        encoding = self._detect_encoding(path)
        try:
            with path.open("r", encoding=encoding, newline="") as stream:
                sample = stream.read(65_536)
                stream.seek(0)
                delimiter = self._detect_delimiter(sample)
                reader = csv.reader(stream, delimiter=delimiter)
                first_row = next(reader, None)
                if first_row is None:
                    raise FileInspectionError(f"CSV file is empty: {path}")
                has_header = self._has_header(sample)
                raw_headers = (
                    first_row
                    if has_header
                    else [f"column_{index}" for index in range(1, len(first_row) + 1)]
                )
                headers = self._normalize_headers(raw_headers)
                requested = set(selected_columns) if selected_columns is not None else None
                loaded_headers = tuple(
                    header
                    for header in headers
                    if requested is None or header in requested
                )
                columns: dict[str, list[str]] = {
                    header: [] for header in loaded_headers
                }
                header_indexes = {
                    header: index
                    for index, header in enumerate(headers)
                    if header in columns
                }
                row_count = 0
                if not has_header:
                    row_count = 1
                    for header, index in header_indexes.items():
                        columns[header].append(first_row[index] if index < len(first_row) else "")
                for row in reader:
                    row_count += 1
                    for header, index in header_indexes.items():
                        columns[header].append(row[index] if index < len(row) else "")
        except (OSError, UnicodeError, csv.Error) as error:
            raise FileInspectionError(f"Could not inspect CSV {path}: {error}") from error

        frozen_columns = {name: tuple(values) for name, values in columns.items()}
        return TabularData(headers, frozen_columns, row_count, encoding, delimiter)

    def inspect_sample(
        self,
        file_path: str | Path,
        *,
        sample_size: int = DISCOVERY_SAMPLE_SIZE,
    ) -> TabularSample:
        """Retain the first ``sample_size`` data rows from every column.

        The prefix is intentionally deterministic. It is evidence for cheap
        column ranking only; callers must load every row of the selected
        finalists before performing temporal inference.
        """

        if sample_size <= 0:
            raise ValueError("sample_size must be greater than zero")

        path = Path(file_path)
        if path.suffix.lower() != ".csv":
            raise FileNotSupportedError(
                f"Unsupported file type {path.suffix!r}; Chronex 0.1 supports CSV files"
            )
        if not path.is_file():
            raise FileInspectionError(f"CSV file does not exist: {path}")

        encoding = self._detect_encoding(path)
        try:
            with path.open("r", encoding=encoding, newline="") as stream:
                raw_sample = stream.read(65_536)
                stream.seek(0)
                delimiter = self._detect_delimiter(raw_sample)
                reader = csv.reader(stream, delimiter=delimiter)
                first_row = next(reader, None)
                if first_row is None:
                    raise FileInspectionError(f"CSV file is empty: {path}")
                has_header = self._has_header(raw_sample)
                raw_headers = (
                    first_row
                    if has_header
                    else [f"column_{index}" for index in range(1, len(first_row) + 1)]
                )
                headers = self._normalize_headers(raw_headers)
                columns: dict[str, list[str]] = {header: [] for header in headers}
                sampled_row_count = 0

                if not has_header:
                    sampled_row_count = 1
                    for index, header in enumerate(headers):
                        columns[header].append(
                            first_row[index] if index < len(first_row) else ""
                        )

                for row in reader:
                    if sampled_row_count >= sample_size:
                        break
                    sampled_row_count += 1
                    for index, header in enumerate(headers):
                        columns[header].append(row[index] if index < len(row) else "")
        except (OSError, UnicodeError, csv.Error) as error:
            raise FileInspectionError(f"Could not inspect CSV {path}: {error}") from error

        frozen_columns = {name: tuple(values) for name, values in columns.items()}
        return TabularSample(
            headers=headers,
            columns=frozen_columns,
            sampled_row_count=sampled_row_count,
            encoding=encoding,
            delimiter=delimiter,
        )

    @staticmethod
    def _detect_encoding(path: Path) -> str:
        try:
            with path.open("rb") as stream:
                sample = stream.read(65_536)
        except OSError as error:
            raise FileInspectionError(f"Could not read CSV {path}: {error}") from error
        for encoding in ENCODING_CANDIDATES:
            try:
                sample.decode(encoding)
            except UnicodeDecodeError:
                continue
            return encoding
        return "latin-1"

    @staticmethod
    def _detect_delimiter(sample: str) -> str:
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters="".join(SUPPORTED_DELIMITERS))
            if dialect.delimiter in SUPPORTED_DELIMITERS:
                return dialect.delimiter
        except csv.Error:
            pass

        first_nonempty = next((line for line in sample.splitlines() if line.strip()), "")
        counts = {delimiter: first_nonempty.count(delimiter) for delimiter in SUPPORTED_DELIMITERS}
        delimiter, count = max(counts.items(), key=lambda item: item[1])
        return delimiter if count else ","

    @staticmethod
    def _has_header(sample: str) -> bool:
        try:
            return csv.Sniffer().has_header(sample)
        except (csv.Error, ValueError):
            first_line = next((line for line in sample.splitlines() if line.strip()), "")
            cells = re.split(r"[,;\t|]", first_line)
            return any(
                re.search(r"[A-Za-z]", cell) is not None
                and re.match(r"^\s*\d{1,4}[-/]\d{1,2}[-/]\d{1,4}", cell) is None
                for cell in cells
            )

    @staticmethod
    def _normalize_headers(raw_headers: list[str]) -> tuple[str, ...]:
        headers: list[str] = []
        seen: dict[str, int] = {}
        for index, raw_header in enumerate(raw_headers, start=1):
            base = raw_header.strip() or f"column_{index}"
            seen[base] = seen.get(base, 0) + 1
            header = base if seen[base] == 1 else f"{base}_{seen[base]}"
            headers.append(header)
        return tuple(headers)
