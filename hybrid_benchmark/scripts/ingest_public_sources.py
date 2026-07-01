from __future__ import annotations

import argparse
import csv
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable, Iterable

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hybrid_benchmark.io_utils import write_jsonl


HF_RAW = "https://huggingface.co/datasets/{repo}/resolve/main/{path}"
TS_SKILL_REPO = "Anonymous-Dataset-H/TS-Skill"
TIMESERIES_EXAM_REPO = "AutonLab/TimeSeriesExam1"
TABLEBENCH_REPO = "Multilingual-Multimodal-NLP/TableBench"
BIRD_INTERACT_REPO = "birdsql/bird-interact-lite"
EXATHLON_GROUND_TRUTH_URL = (
    "https://raw.githubusercontent.com/exathlonbenchmark/exathlon/master/data/raw/ground_truth.zip"
)


def write_tasks_jsonl(path: Path, tasks: list[dict[str, Any]]) -> None:
    write_jsonl(path, tasks)


def _download(url: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as response:
        path.write_bytes(response.read())


def _download_hf(repo: str, remote_path: str, target: Path) -> None:
    _download(HF_RAW.format(repo=repo, path=remote_path), target)


def download_ts_skill_assets(
    rows: Iterable[dict[str, Any]],
    *,
    raw_dir: Path,
    downloader: Callable[[str, str, Path], None] = _download_hf,
) -> dict[str, int]:
    seen: set[str] = set()
    downloaded = 0
    existing = 0
    missing_name = 0
    for row in rows:
        ts_file = str(row.get("ts_file") or "")
        if not ts_file:
            missing_name += 1
            continue
        if ts_file in seen:
            continue
        seen.add(ts_file)
        target = raw_dir / "ts" / ts_file
        if target.exists() and target.stat().st_size > 0:
            existing += 1
            continue
        downloader(TS_SKILL_REPO, f"ts/{ts_file}", target)
        downloaded += 1
    return {
        "unique_assets": len(seen),
        "downloaded_assets": downloaded,
        "existing_assets": existing,
        "missing_asset_names": missing_name,
    }


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _limit(rows: list[dict[str, Any]], sample_limit: int | None) -> list[dict[str, Any]]:
    return rows if sample_limit is None else rows[:sample_limit]


def normalize_ts_skill_records(
    rows: Iterable[dict[str, Any]],
    *,
    raw_dir: Path,
) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for row in rows:
        ts_file = str(row.get("ts_file", ""))
        stem = Path(ts_file).stem or f"row_{len(tasks) + 1}"
        seen[stem] = seen.get(stem, 0) + 1
        asset_path = raw_dir / "ts" / ts_file
        context = {
            "category": row.get("category"),
            "metric": row.get("metric"),
            "ts_file": ts_file,
        }
        if ts_file and not asset_path.exists():
            context["hf_asset_url"] = HF_RAW.format(repo=TS_SKILL_REPO, path=f"ts/{ts_file}")
        task = {
            "id": f"{stem}:{seen[stem]}",
            "question": str(row.get("question", "")),
            "answer": row.get("answer"),
            "skill": str(row.get("sk_type", "")),
            "category": str(row.get("category", "")),
            "input_files": [str(asset_path)] if asset_path.exists() else [],
            "input_context": context,
        }
        tasks.append(task)
    return tasks


def normalize_timeseries_exam_records(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for index, row in enumerate(rows, start=1):
        context = {
            "options": row.get("options", []),
            "question_type": row.get("question_type"),
        }
        for key in ("ts1", "ts2", "ts", "series"):
            if key in row:
                context[key] = row[key]
        tasks.append(
            {
                "id": f"timeseries_exam_{index}",
                "question": str(row.get("question", "")),
                "answer": row.get("answer"),
                "category": str(row.get("question_type", "")),
                "input_context": context,
            }
        )
    return tasks


def normalize_tablebench_records(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for index, row in enumerate(rows, start=1):
        base_id = str(row.get("id") or f"tablebench_{index}")
        seen[base_id] = seen.get(base_id, 0) + 1
        row_id = base_id if seen[base_id] == 1 else f"{base_id}:{seen[base_id]}"
        tasks.append(
            {
                "id": row_id,
                "question": str(row.get("question", "")),
                "answer": row.get("answer"),
                "category": str(row.get("qtype", "")),
                "template": str(row.get("qsubtype", "")),
                "input_context": {"table": row.get("table")},
            }
        )
    return tasks


def normalize_bird_interact_records(
    rows: Iterable[dict[str, Any]],
    *,
    raw_dir: Path,
) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for index, row in enumerate(rows, start=1):
        database = str(row.get("selected_database", ""))
        files = [
            raw_dir / database / f"{database}_schema.txt",
            raw_dir / database / f"{database}_kb.jsonl",
            raw_dir / database / f"{database}_column_meaning_base.json",
        ]
        tasks.append(
            {
                "id": str(row.get("instance_id") or f"bird_interact_{index}"),
                "goal": str(row.get("query") or row.get("amb_user_query") or ""),
                "gold_sql": row.get("sol_sql"),
                "category": str(row.get("difficulty_tier", "")),
                "input_files": [str(path) for path in files if path.exists()],
                "input_context": {
                    "selected_database": database,
                    "amb_user_query": row.get("amb_user_query"),
                    "conditions": row.get("conditions"),
                    "follow_up": row.get("follow_up"),
                    "user_query_ambiguity": row.get("user_query_ambiguity"),
                    "knowledge_ambiguity": row.get("knowledge_ambiguity"),
                    "runner_contract": (
                        "Only the listed schema, knowledge-base, and column-meaning files are exposed. "
                        "Return the SQL query; do not search for a database file unless it appears in "
                        "the input file list."
                    ),
                },
            }
        )
    return tasks


def _float_or_none(value: Any) -> float | None:
    if value in (None, ""):
        return None
    return float(value)


def normalize_exathlon_records(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for row in rows:
        trace_name = str(row.get("trace_name", ""))
        seen[trace_name] = seen.get(trace_name, 0) + 1
        root_start = _float_or_none(row.get("root_cause_start"))
        root_end = _float_or_none(row.get("root_cause_end"))
        effect_end = _float_or_none(row.get("extended_effect_end"))
        root_window = [root_start, root_end]
        effect_window = [root_end, effect_end]
        anomaly_type = str(row.get("anomaly_type", ""))
        tasks.append(
            {
                "id": f"{trace_name}:{seen[trace_name]}",
                "question": (
                    f"For Exathlon trace {trace_name}, identify the root-cause interval "
                    f"and extended effect interval for anomaly type {anomaly_type}."
                ),
                "answer": {
                    "root_cause_window": root_window,
                    "effect_window": effect_window,
                    "anomaly_type": anomaly_type,
                },
                "category": anomaly_type,
                "input_context": {
                    "trace_name": trace_name,
                    "trace_type": row.get("trace_type"),
                    "anomaly_type": anomaly_type,
                    "anomaly_details": row.get("anomaly_details"),
                    "root_cause_window": root_window,
                    "effect_window": effect_window,
                    "runner_contract": (
                        "The ground-truth windows in this input context are the authoritative evidence "
                        "for the interval answer. Raw trace files are not exposed for this task."
                    ),
                },
                "root_cause_window": root_window,
                "effect_window": effect_window,
            }
        )
    return tasks


def normalize_petshop_issue(*, issue_dir: Path, scenario_root: Path) -> dict[str, Any]:
    target_path = issue_dir / "target.json"
    target = _read_json(target_path)
    metrics_path = issue_dir / "metrics.csv"
    graph_path = scenario_root / "graph.csv"
    scenario = scenario_root.name
    split = issue_dir.parent.name
    issue_id = issue_dir.name
    root_cause = target.get("root_cause", {})
    target_info = target.get("target", {})
    root_node = root_cause.get("node")
    return {
        "id": f"{scenario}:{split}:{issue_id}",
        "question": (
            "Rank the most likely root-cause component for the observed PetShop "
            f"{target_info.get('metric', 'metric')} issue on {target_info.get('node', 'the target')}."
        ),
        "answer": [root_node] if root_node else [],
        "category": "root_cause_analysis",
        "input_files": [str(path) for path in (metrics_path, target_path, graph_path) if path.exists()],
        "input_context": {
            "scenario": scenario,
            "split": split,
            "issue": issue_id,
            "target": target_info,
            "root_cause": root_cause,
        },
    }


def normalize_petshop_repo(repo_root: Path, *, raw_dir: Path) -> list[dict[str, Any]]:
    dataset_root = repo_root / "dataset"
    target_dataset = raw_dir / "source_dataset"
    if target_dataset.exists():
        shutil.rmtree(target_dataset)
    shutil.copytree(dataset_root, target_dataset)
    tasks: list[dict[str, Any]] = []
    for target_path in sorted(target_dataset.glob("*/test/issue_*/target.json")):
        tasks.append(
            normalize_petshop_issue(
                issue_dir=target_path.parent,
                scenario_root=target_path.parents[2],
            )
        )
    return tasks


def _download_bird_support_files(raw_dir: Path) -> None:
    api_url = f"https://huggingface.co/api/datasets/{BIRD_INTERACT_REPO}/tree/main?recursive=1"
    with urllib.request.urlopen(api_url, timeout=120) as response:
        entries = json.loads(response.read().decode("utf-8"))
    for entry in entries:
        path = entry.get("path", "")
        if entry.get("type") == "file" and (
            path.endswith("_schema.txt")
            or path.endswith("_kb.jsonl")
            or path.endswith("_column_meaning_base.json")
        ):
            _download_hf(BIRD_INTERACT_REPO, path, raw_dir / path)


def ingest_hf_sources(root: Path, sample_limit: int | None) -> dict[str, Any]:
    manifest: dict[str, Any] = {}

    ts_dir = root / "data/raw/ts_skill"
    ts_source = ts_dir / "source/ts_skill_qa.jsonl"
    _download_hf(TS_SKILL_REPO, "ts_skill_qa.jsonl", ts_source)
    ts_rows = _limit(_read_jsonl(ts_source), sample_limit)
    ts_asset_manifest = download_ts_skill_assets(ts_rows, raw_dir=ts_dir)
    ts_tasks = normalize_ts_skill_records(ts_rows, raw_dir=ts_dir)
    write_tasks_jsonl(ts_dir / "tasks.jsonl", ts_tasks)
    manifest["ts_skill"] = {
        "status": "ok",
        "tasks": len(ts_tasks),
        "source": TS_SKILL_REPO,
        **ts_asset_manifest,
    }

    exam_dir = root / "data/raw/timeseries_exam"
    exam_source = exam_dir / "source/qa_dataset.json"
    _download_hf(TIMESERIES_EXAM_REPO, "qa_dataset.json", exam_source)
    exam_rows = _limit(_read_json(exam_source), sample_limit)
    exam_tasks = normalize_timeseries_exam_records(exam_rows)
    write_tasks_jsonl(exam_dir / "tasks.jsonl", exam_tasks)
    manifest["timeseries_exam"] = {
        "status": "ok",
        "tasks": len(exam_tasks),
        "source": TIMESERIES_EXAM_REPO,
    }

    table_dir = root / "data/raw/tablebench"
    table_source = table_dir / "source/TableBench.jsonl"
    _download_hf(TABLEBENCH_REPO, "TableBench.jsonl", table_source)
    table_rows = _limit(_read_jsonl(table_source), sample_limit)
    table_tasks = normalize_tablebench_records(table_rows)
    write_tasks_jsonl(table_dir / "tasks.jsonl", table_tasks)
    manifest["tablebench"] = {"status": "ok", "tasks": len(table_tasks), "source": TABLEBENCH_REPO}

    bird_dir = root / "data/raw/bird_interact_mini"
    _download_bird_support_files(bird_dir)
    bird_source = bird_dir / "source/bird_interact_data.jsonl"
    _download_hf(BIRD_INTERACT_REPO, "bird_interact_data.jsonl", bird_source)
    bird_rows = _limit(_read_jsonl(bird_source), sample_limit)
    bird_tasks = normalize_bird_interact_records(bird_rows, raw_dir=bird_dir)
    write_tasks_jsonl(bird_dir / "tasks.jsonl", bird_tasks)
    manifest["bird_interact"] = {
        "status": "ok",
        "tasks": len(bird_tasks),
        "source": BIRD_INTERACT_REPO,
    }
    return manifest


def ingest_petshop(root: Path, petshop_repo: Path | None) -> dict[str, Any]:
    if petshop_repo is None or not (petshop_repo / "dataset").exists():
        return {
            "status": "blocked",
            "reason": "PetShop repo not provided; pass --petshop-repo /path/to/petshop-root-cause-analysis",
        }
    raw_dir = root / "data/raw/petshop"
    tasks = normalize_petshop_repo(petshop_repo, raw_dir=raw_dir)
    write_tasks_jsonl(raw_dir / "tasks.jsonl", tasks)
    return {
        "status": "ok",
        "tasks": len(tasks),
        "source": "https://github.com/amazon-science/petshop-root-cause-analysis",
    }


def ingest_exathlon(root: Path, sample_limit: int | None) -> dict[str, Any]:
    raw_dir = root / "data/raw/exathlon"
    source_zip = raw_dir / "source/ground_truth.zip"
    source_csv = raw_dir / "source/ground_truth.csv"
    _download(EXATHLON_GROUND_TRUTH_URL, source_zip)
    with zipfile.ZipFile(source_zip) as archive:
        with archive.open("data/raw/ground_truth.csv") as source:
            source_csv.parent.mkdir(parents=True, exist_ok=True)
            source_csv.write_bytes(source.read())
    with source_csv.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    tasks = normalize_exathlon_records(_limit(rows, sample_limit))
    write_tasks_jsonl(raw_dir / "tasks.jsonl", tasks)
    return {
        "status": "ok",
        "tasks": len(tasks),
        "source": "https://github.com/exathlonbenchmark/exathlon",
    }


def build_manifest(root: Path, sample_limit: int | None, petshop_repo: Path | None) -> dict[str, Any]:
    manifest = ingest_hf_sources(root, sample_limit)
    manifest["petshop"] = ingest_petshop(root, petshop_repo)
    manifest["exathlon"] = ingest_exathlon(root, sample_limit)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--sample-limit", type=int)
    parser.add_argument("--petshop-repo", type=Path)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("outputs/benchmark_pool/public_ingest_manifest.json"),
    )
    args = parser.parse_args()

    root = args.root.resolve()
    manifest = build_manifest(
        root,
        sample_limit=args.sample_limit,
        petshop_repo=args.petshop_repo.resolve() if args.petshop_repo else None,
    )
    manifest_path = args.manifest if args.manifest.is_absolute() else root / args.manifest
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
