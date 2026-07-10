from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pandas as pd


def _require_empty_directory(path: Path) -> None:
    if path.exists():
        raise FileExistsError(f"metamorphic target already exists: {path}")
    path.mkdir(parents=True)


def row_order_shuffle_bundle(
    source_dir: Path,
    target_dir: Path,
    *,
    seed: int,
) -> None:
    """Shuffle every CSV by a stable SHA256 row key without changing rows."""
    _require_empty_directory(target_dir)
    for source in sorted(source_dir.iterdir()):
        if not source.is_file():
            continue
        target = target_dir / source.name
        if source.suffix.lower() != ".csv":
            shutil.copyfile(source, target)
            continue
        with source.open("rb") as handle:
            header = handle.readline()
            rows = handle.readlines()
        rows.sort(
            key=lambda row: hashlib.sha256(
                str(seed).encode("ascii") + b"|" + source.name.encode() + b"|" + row
            ).digest()
        )
        with target.open("wb") as handle:
            handle.write(header)
            handle.writelines(rows)


def date_shift_bundle(
    source_dir: Path,
    target_dir: Path,
    *,
    dataset: str,
    days: int,
) -> None:
    """Shift physical date columns while preserving entity and numeric values."""
    _require_empty_directory(target_dir)
    shift_files = (
        {"calendar.csv"} if dataset == "m5" else {"train.csv", "transactions.csv"}
    )
    for source in sorted(source_dir.iterdir()):
        if not source.is_file():
            continue
        target = target_dir / source.name
        if source.name not in shift_files:
            shutil.copyfile(source, target)
            continue
        frame = pd.read_csv(source, dtype=str, keep_default_na=False)
        if "date" not in frame:
            raise ValueError(f"date-shift source lacks date column: {source}")
        dates = pd.to_datetime(frame["date"], errors="coerce")
        if dates.isna().any():
            raise ValueError(f"date-shift source contains invalid dates: {source}")
        frame["date"] = (dates + pd.Timedelta(days=days)).dt.strftime("%Y-%m-%d")
        frame.to_csv(target, index=False, lineterminator="\n")
