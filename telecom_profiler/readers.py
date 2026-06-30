from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence
import csv
import hashlib
import json
import re


SUPPORTED_EXTENSIONS = {".csv", ".tsv", ".xlsx", ".xlsm", ".parquet", ".json", ".jsonl", ".ndjson"}


@dataclass
class TableData:
    table_id: str
    file_path: str
    file_type: str
    sheet_name: str | None
    columns: list[str]
    rows: list[dict[str, Any]]
    n_rows: int
    read_warnings: list[str] = field(default_factory=list)


@dataclass
class ReadResult:
    tables: list[TableData] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class DiscoveredTableFile:
    path: Path
    data_root: Path
    file_path: str
    table_id_prefix: str | None


@dataclass
class DiscoveryResult:
    files: list[DiscoveredTableFile]
    scan_summary: dict[str, Any]


def discover_table_files(
    data_roots: Sequence[Path],
    max_files: int | None = None,
) -> DiscoveryResult:
    roots = [Path(root) for root in data_roots]
    multi_root = len(roots) > 1
    total_files_seen = 0
    supported_candidates: list[DiscoveredTableFile] = []
    skipped_by_reason: Counter[str] = Counter()
    skipped_by_suffix: Counter[str] = Counter()
    skipped_examples: list[dict[str, str]] = []

    for index, root in enumerate(roots, start=1):
        root_alias = f"root_{index}" if multi_root else None
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            total_files_seen += 1
            display_path = _display_path(path, root, root_alias)
            reason = _skip_reason(path, root)
            if reason is None and path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                reason = "unsupported_suffix"
            if reason is not None:
                _record_skip(
                    skipped_by_reason,
                    skipped_by_suffix,
                    skipped_examples,
                    path,
                    display_path,
                    reason,
                )
                continue
            supported_candidates.append(
                DiscoveredTableFile(
                    path=path,
                    data_root=root,
                    file_path=display_path,
                    table_id_prefix=root_alias,
                )
            )

    max_files_truncated = max_files is not None and len(supported_candidates) > max_files
    if max_files is None:
        files = supported_candidates
    else:
        files = supported_candidates[:max_files]
        for skipped in supported_candidates[max_files:]:
            _record_skip(
                skipped_by_reason,
                skipped_by_suffix,
                skipped_examples,
                skipped.path,
                skipped.file_path,
                "max_files",
            )

    scan_summary = {
        "input_roots": [str(root) for root in roots],
        "total_files_seen": total_files_seen,
        "supported_files_scanned": len(files),
        "skipped_files": sum(skipped_by_reason.values()),
        "skipped_by_reason": dict(sorted(skipped_by_reason.items())),
        "skipped_by_suffix": dict(sorted(skipped_by_suffix.items())),
        "max_files": max_files,
        "max_files_truncated": max_files_truncated,
        "skipped_examples": skipped_examples[:50],
    }
    return DiscoveryResult(files=files, scan_summary=scan_summary)


def discover_files(data_root: Path, max_files: int | None = None) -> list[Path]:
    return [
        discovered.path
        for discovered in discover_table_files([Path(data_root)], max_files=max_files).files
    ]


def make_table_id(
    path: Path,
    data_root: Path,
    sheet_name: str | None = None,
    namespace: str | None = None,
) -> str:
    try:
        rel = path.relative_to(data_root)
    except ValueError:
        rel = path
    base = rel.as_posix()
    if namespace:
        base = f"{namespace}/{base}"
    if sheet_name:
        base = f"{base}__{sheet_name}"
    slug = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "_", base).strip("_").lower()
    digest = hashlib.sha1(base.encode("utf-8")).hexdigest()[:8]
    return f"{slug}_{digest}"


def _display_path(path: Path, data_root: Path, root_alias: str | None) -> str:
    try:
        rel = path.relative_to(data_root).as_posix()
    except ValueError:
        rel = path.name
    if root_alias:
        return f"{root_alias}/{rel}"
    return str(path)


def _skip_reason(path: Path, data_root: Path) -> str | None:
    name = path.name
    if name == ".DS_Store":
        return "system_file"
    if name.startswith("~$"):
        return "office_lock_file"
    try:
        rel_parts = path.relative_to(data_root).parts
    except ValueError:
        rel_parts = path.parts
    if any(part.startswith(".") for part in rel_parts):
        return "hidden_file"
    if name.startswith("~") or name.endswith("~") or path.suffix.lower() in {
        ".tmp",
        ".temp",
        ".bak",
        ".swp",
        ".crdownload",
    }:
        return "temporary_file"
    return None


def _record_skip(
    skipped_by_reason: Counter[str],
    skipped_by_suffix: Counter[str],
    skipped_examples: list[dict[str, str]],
    path: Path,
    display_path: str,
    reason: str,
) -> None:
    skipped_by_reason[reason] += 1
    skipped_by_suffix[path.suffix.lower()] += 1
    if len(skipped_examples) < 50:
        skipped_examples.append(
            {
                "file_path": display_path,
                "suffix": path.suffix.lower(),
                "reason": reason,
            }
        )


def read_table_file(path: Path, data_root: Path, scan_rows: int = 5000) -> ReadResult:
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv"}:
        return _read_delimited(path, data_root, scan_rows, "\t" if suffix == ".tsv" else ",")
    if suffix in {".jsonl", ".ndjson"}:
        return _read_json_lines(path, data_root, scan_rows)
    if suffix == ".json":
        return _read_json(path, data_root, scan_rows)
    if suffix in {".xlsx", ".xlsm"}:
        return _read_xlsx(path, data_root, scan_rows)
    if suffix == ".parquet":
        return _read_parquet(path, data_root, scan_rows)
    return ReadResult(
        warnings=[
            {
                "level": "warning",
                "category": "unsupported_file_type",
                "file_path": str(path),
                "message": f"Unsupported file type: {suffix}",
            }
        ]
    )


def _decode_text(path: Path) -> str:
    last_error: UnicodeDecodeError | None = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    return path.read_text()


def _dedupe_columns(columns: list[Any]) -> tuple[list[str], list[str]]:
    seen: dict[str, int] = {}
    deduped: list[str] = []
    warnings: list[str] = []
    for idx, column in enumerate(columns):
        name = str(column).strip() if column not in (None, "") else f"unnamed_{idx + 1}"
        count = seen.get(name, 0)
        seen[name] = count + 1
        if count:
            new_name = f"{name}_{count + 1}"
            warnings.append(f"Duplicate column '{name}' renamed to '{new_name}'.")
            name = new_name
        deduped.append(name)
    return deduped, warnings


def _read_delimited(path: Path, data_root: Path, scan_rows: int, delimiter: str) -> ReadResult:
    try:
        text = _decode_text(path)
    except UnicodeDecodeError as exc:
        return ReadResult(
            warnings=[
                {
                    "level": "error",
                    "category": "decode_error",
                    "file_path": str(path),
                    "message": str(exc),
                }
            ]
        )
    rows_iter = csv.reader(text.splitlines(), delimiter=delimiter)
    try:
        header = next(rows_iter)
    except StopIteration:
        return ReadResult(
            warnings=[
                {
                    "level": "warning",
                    "category": "empty_table",
                    "file_path": str(path),
                    "message": "File has no header row.",
                }
            ]
        )
    columns, read_warnings = _dedupe_columns(header)
    rows: list[dict[str, Any]] = []
    n_rows = 0
    for raw_row in rows_iter:
        n_rows += 1
        if len(rows) >= scan_rows:
            continue
        padded = raw_row + [None] * max(0, len(columns) - len(raw_row))
        rows.append({column: padded[idx] if idx < len(padded) else None for idx, column in enumerate(columns)})

    table = TableData(
        table_id=make_table_id(path, data_root),
        file_path=str(path),
        file_type=path.suffix.lower().lstrip("."),
        sheet_name=None,
        columns=columns,
        rows=rows,
        n_rows=n_rows,
        read_warnings=read_warnings,
    )
    return ReadResult(tables=[table])


def _read_json_lines(path: Path, data_root: Path, scan_rows: int) -> ReadResult:
    warnings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    columns: list[str] = []
    n_rows = 0
    for line_no, line in enumerate(_decode_text(path).splitlines(), start=1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            warnings.append(
                {
                    "level": "warning",
                    "category": "json_decode_error",
                    "file_path": str(path),
                    "message": f"Line {line_no}: {exc}",
                }
            )
            continue
        if not isinstance(obj, dict):
            warnings.append(
                {
                    "level": "warning",
                    "category": "json_shape_error",
                    "file_path": str(path),
                    "message": f"Line {line_no} is not a JSON object.",
                }
            )
            continue
        n_rows += 1
        for key in obj:
            if key not in columns:
                columns.append(str(key))
        if len(rows) < scan_rows:
            rows.append({str(key): value for key, value in obj.items()})

    table = TableData(
        table_id=make_table_id(path, data_root),
        file_path=str(path),
        file_type=path.suffix.lower().lstrip("."),
        sheet_name=None,
        columns=columns,
        rows=rows,
        n_rows=n_rows,
    )
    return ReadResult(tables=[table], warnings=warnings)


def _read_json(path: Path, data_root: Path, scan_rows: int) -> ReadResult:
    try:
        payload = json.loads(_decode_text(path))
    except json.JSONDecodeError as exc:
        return ReadResult(
            warnings=[
                {
                    "level": "error",
                    "category": "json_decode_error",
                    "file_path": str(path),
                    "message": str(exc),
                }
            ]
        )
    if isinstance(payload, list):
        records = [item for item in payload if isinstance(item, dict)]
    elif isinstance(payload, dict):
        records = []
        for value in payload.values():
            if isinstance(value, list) and all(isinstance(item, dict) for item in value):
                records = value
                break
        if not records:
            records = [payload]
    else:
        records = []

    columns: list[str] = []
    for record in records[:scan_rows]:
        for key in record:
            if key not in columns:
                columns.append(str(key))
    table = TableData(
        table_id=make_table_id(path, data_root),
        file_path=str(path),
        file_type="json",
        sheet_name=None,
        columns=columns,
        rows=[{str(key): value for key, value in record.items()} for record in records[:scan_rows]],
        n_rows=len(records),
    )
    return ReadResult(tables=[table])


def _read_xlsx(path: Path, data_root: Path, scan_rows: int) -> ReadResult:
    try:
        from openpyxl import load_workbook
    except ImportError:
        return ReadResult(
            warnings=[
                {
                    "level": "warning",
                    "category": "missing_optional_dependency",
                    "file_path": str(path),
                    "message": "openpyxl is required to read XLSX files.",
                }
            ]
        )

    workbook = load_workbook(path, read_only=True, data_only=True)
    tables: list[TableData] = []
    for sheet in workbook.worksheets:
        row_iter = sheet.iter_rows(values_only=True)
        try:
            header = next(row_iter)
        except StopIteration:
            continue
        columns, read_warnings = _dedupe_columns(list(header))
        rows: list[dict[str, Any]] = []
        n_rows = 0
        for raw_row in row_iter:
            if all(value in (None, "") for value in raw_row):
                continue
            n_rows += 1
            if len(rows) >= scan_rows:
                continue
            padded = list(raw_row) + [None] * max(0, len(columns) - len(raw_row))
            rows.append({column: padded[idx] if idx < len(padded) else None for idx, column in enumerate(columns)})
        tables.append(
            TableData(
                table_id=make_table_id(path, data_root, sheet.title),
                file_path=str(path),
                file_type=path.suffix.lower().lstrip("."),
                sheet_name=sheet.title,
                columns=columns,
                rows=rows,
                n_rows=n_rows,
                read_warnings=read_warnings,
            )
        )
    workbook.close()
    return ReadResult(tables=tables)


def _read_parquet(path: Path, data_root: Path, scan_rows: int) -> ReadResult:
    try:
        import pyarrow.parquet as pq
    except ImportError:
        return ReadResult(
            warnings=[
                {
                    "level": "warning",
                    "category": "missing_optional_dependency",
                    "file_path": str(path),
                    "message": "pyarrow is required to read Parquet files.",
                }
            ]
        )

    parquet = pq.ParquetFile(path)
    columns = list(parquet.schema.names)
    rows: list[dict[str, Any]] = []
    for batch in parquet.iter_batches(batch_size=min(max(scan_rows, 1), 1024)):
        for record in batch.to_pylist():
            rows.append(record)
            if len(rows) >= scan_rows:
                break
        if len(rows) >= scan_rows:
            break
    table = TableData(
        table_id=make_table_id(path, data_root),
        file_path=str(path),
        file_type="parquet",
        sheet_name=None,
        columns=columns,
        rows=rows,
        n_rows=parquet.metadata.num_rows,
    )
    return ReadResult(tables=[table])
