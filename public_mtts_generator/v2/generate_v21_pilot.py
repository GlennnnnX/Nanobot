from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from public_mtts_generator.v2.generate_pilot import generate_pilot as _generate_pilot
from public_mtts_generator.v2.models import (
    OLIST_DELAY_CASCADE_FAMILY,
    V21_PILOT_FAMILIES,
)


def generate_v21_pilot(
    *,
    output_root: Path,
    olist_root: Path,
    favorita_root: Path,
    favorita_train_cache: Path | None = None,
) -> dict[str, Any]:
    return _generate_pilot(
        output_root=output_root,
        m5_root=None,
        favorita_root=favorita_root,
        olist_root=olist_root,
        favorita_train_cache=favorita_train_cache,
        family_names=V21_PILOT_FAMILIES,
        tasks_per_family=4,
        tasks_per_family_overrides={OLIST_DELAY_CASCADE_FAMILY: 3},
        pilot_label="v2.1",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument(
        "--olist-root", type=Path, default=Path("data/raw/olist")
    )
    parser.add_argument(
        "--favorita-root", type=Path, default=Path("data/raw/favorita")
    )
    parser.add_argument("--favorita-train-cache", type=Path)
    args = parser.parse_args()
    result = generate_v21_pilot(
        output_root=args.output_root.resolve(),
        olist_root=args.olist_root.resolve(),
        favorita_root=args.favorita_root.resolve(),
        favorita_train_cache=(
            args.favorita_train_cache.resolve()
            if args.favorita_train_cache is not None
            else None
        ),
    )
    print(
        "generated Public MTTS v2.1 probe: "
        f"7 base, 14 variants, tree={result['output_tree_sha256']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
