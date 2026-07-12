from __future__ import annotations

import csv
import hashlib
import json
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
        with source.open(encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, None)
            if header is None:
                raise ValueError(f"row-shuffle source is empty: {source}")
            rows = list(reader)
        rows.sort(
            key=lambda row: hashlib.sha256(
                str(seed).encode("ascii")
                + b"|"
                + source.name.encode()
                + b"|"
                + json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode(
                    "utf-8"
                )
            ).digest()
        )
        with target.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(rows)


def date_shift_bundle(
    source_dir: Path,
    target_dir: Path,
    *,
    dataset: str,
    days: int,
) -> None:
    """Shift physical date columns while preserving entity and numeric values."""
    _require_empty_directory(target_dir)
    date_columns = {
        "m5": {"calendar.csv": ("date",)},
        "favorita": {
            "train.csv": ("date",),
            "transactions.csv": ("date",),
        },
        "olist": {
            "olist_orders_dataset.csv": (
                "order_purchase_timestamp",
                "order_approved_at",
                "order_delivered_carrier_date",
                "order_delivered_customer_date",
                "order_estimated_delivery_date",
            ),
            "olist_order_items_dataset.csv": ("shipping_limit_date",),
            "olist_order_reviews_dataset.csv": (
                "review_creation_date",
                "review_answer_timestamp",
            ),
        },
    }
    if dataset not in date_columns:
        raise ValueError(f"unsupported date-shift dataset: {dataset}")
    for source in sorted(source_dir.iterdir()):
        if not source.is_file():
            continue
        target = target_dir / source.name
        columns = date_columns[dataset].get(source.name)
        if columns is None:
            shutil.copyfile(source, target)
            continue
        frame = pd.read_csv(source, dtype=str, keep_default_na=False)
        for column in columns:
            if column not in frame:
                raise ValueError(
                    f"date-shift source lacks {column} column: {source}"
                )
            present = frame[column].str.strip().ne("")
            parsed = pd.to_datetime(frame.loc[present, column], errors="coerce")
            if parsed.isna().any():
                raise ValueError(
                    f"date-shift source contains invalid {column}: {source}"
                )
            shifted = parsed + pd.Timedelta(days=days)
            timestamp_column = frame.loc[present, column].str.contains(":").any()
            date_format = "%Y-%m-%d %H:%M:%S" if timestamp_column else "%Y-%m-%d"
            frame.loc[present, column] = shifted.dt.strftime(date_format)
        frame.to_csv(target, index=False, lineterminator="\n")
