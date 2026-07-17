from __future__ import annotations

import argparse
import csv
from collections import Counter
import gzip
import io
import json
from pathlib import Path
import shutil
import tarfile
from typing import Any

from hybrid_benchmark.experiment_manifest import canonical_sha256, sha256_file
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl

from .p2_share_evaluator import EVALUATOR_CONTRACT, EVALUATOR_CONTRACT_SHA256


BUNDLE_VERSION = "generator_v3_p2_colleague_share_v1"
PUBLIC_TASK_FIELDS = (
    "task_id",
    "question",
    "input_files",
    "answer_contract",
    "expected_output_schema",
)
FORBIDDEN_TEXT = (
    "/Users/",
    "/private/tmp/",
    ".envrc",
    "OPENAI_API_KEY",
    "VOLCENGINE_API_KEY",
    "dashscope.aliyuncs.com",
)


def export_bundle(
    *,
    agent_tasks_path: Path,
    input_root: Path,
    cohort_manifest_path: Path,
    p2_manifest_path: Path,
    out_dir: Path,
    expected_count: int = 50,
) -> dict[str, Any]:
    if out_dir.exists():
        raise FileExistsError(f"output directory already exists: {out_dir}")
    tasks = read_jsonl(agent_tasks_path)
    if len(tasks) != expected_count:
        raise ValueError(f"expected {expected_count} tasks, got {len(tasks)}")
    task_ids = [str(task.get("task_id") or "") for task in tasks]
    if "" in task_ids or len(task_ids) != len(set(task_ids)):
        raise ValueError("tasks require unique non-empty task_id")

    cohort_manifest = _read_json(cohort_manifest_path)
    p2_manifest = _read_json(p2_manifest_path)
    if cohort_manifest.get("task_count") != expected_count:
        raise ValueError("cohort manifest task_count mismatch")
    if p2_manifest.get("selected_task_ids") != task_ids:
        raise ValueError("P2 manifest task order mismatch")
    if p2_manifest.get("task_count") != expected_count:
        raise ValueError("P2 manifest task_count mismatch")

    public_tasks: list[dict[str, Any]] = []
    catalog_rows: list[dict[str, Any]] = []
    input_paths: set[Path] = set()
    for task in tasks:
        missing = [field for field in PUBLIC_TASK_FIELDS if field not in task]
        if missing:
            raise ValueError(f"task missing public fields: {task['task_id']}")
        public = {field: task[field] for field in PUBLIC_TASK_FIELDS}
        if public["answer_contract"] != "raw_json":
            raise ValueError(f"unexpected answer contract: {task['task_id']}")
        for value in public["input_files"]:
            relative = Path(str(value))
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError(f"unsafe input path: {value}")
            source = input_root / relative
            if not source.is_file():
                raise FileNotFoundError(f"missing task input: {relative}")
            input_paths.add(relative)
        public_tasks.append(public)
        catalog_rows.append(_catalog_row(task))

    out_dir.mkdir(parents=True)
    (out_dir / "tasks").mkdir()
    (out_dir / "evaluator").mkdir()
    write_jsonl(out_dir / "tasks.jsonl", public_tasks)
    write_jsonl(out_dir / "task_catalog.jsonl", catalog_rows)
    write_jsonl(
        out_dir / "answers.template.jsonl",
        [{"task_id": task_id, "final_answer": ""} for task_id in task_ids],
    )
    for task in public_tasks:
        suffix = task["task_id"].rsplit(":", 1)[-1]
        inputs = "\n".join(f"- `{path}`" for path in task["input_files"])
        (out_dir / "tasks" / f"{suffix}.md").write_text(
            f"# Task {suffix}\n\n{task['question']}\n\n## Input files\n\n{inputs}\n",
            encoding="utf-8",
        )
    for relative in sorted(input_paths):
        target = out_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(input_root / relative, target)

    dataset_summary = {
        relative.as_posix(): _csv_summary(out_dir / relative)
        for relative in sorted(input_paths)
    }
    (out_dir / "dataset_summary.json").write_text(
        json.dumps(dataset_summary, ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )

    evaluator_source = Path(__file__).with_name("p2_share_evaluator.py")
    shutil.copyfile(evaluator_source, out_dir / "evaluator" / "evaluate.py")
    (out_dir / "evaluator" / "evaluator_contract.json").write_text(
        json.dumps(EVALUATOR_CONTRACT, ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    (out_dir / "verify.py").write_text(_verify_script(), encoding="utf-8")
    (out_dir / "README.md").write_text(
        _readme(expected_count, catalog_rows, dataset_summary), encoding="utf-8"
    )
    (out_dir / "DATA_NOTICE.md").write_text(_data_notice(), encoding="utf-8")

    payload_files = _file_records(out_dir)
    manifest = {
        "bundle_version": BUNDLE_VERSION,
        "task_count": expected_count,
        "selected_task_ids": task_ids,
        "public_task_fields": list(PUBLIC_TASK_FIELDS),
        "shared_input_files": [str(path) for path in sorted(input_paths)],
        "evaluator_contract_sha256": EVALUATOR_CONTRACT_SHA256,
        "source_lineage": {
            "agent_tasks_sha256": sha256_file(agent_tasks_path),
            "cohort_identity_sha256": cohort_manifest["identity_sha256"],
            "cohort_manifest_sha256": sha256_file(cohort_manifest_path),
            "p2_manifest_sha256": sha256_file(p2_manifest_path),
        },
        "excluded": [
            "hidden gold and gold program",
            "baseline outputs and scores",
            "human audit labels",
            "provider configuration and credentials",
            "local paths, workspaces, sessions, and environment files",
        ],
        "files": payload_files,
    }
    manifest["identity_sha256"] = canonical_sha256(manifest)
    (out_dir / "bundle_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    sums = _file_records(out_dir)
    (out_dir / "SHA256SUMS").write_text(
        "".join(f"{row['sha256']}  {row['path']}\n" for row in sums),
        encoding="utf-8",
    )
    _assert_sanitized(out_dir)
    return manifest


def create_deterministic_archive(bundle_dir: Path, archive_path: Path) -> None:
    if archive_path.exists():
        raise FileExistsError(f"archive already exists: {archive_path}")
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    root_name = bundle_dir.name
    with archive_path.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as zipped:
            with tarfile.open(fileobj=zipped, mode="w", format=tarfile.USTAR_FORMAT) as tar:
                _add_directory(tar, root_name)
                for path in sorted(bundle_dir.rglob("*"), key=lambda item: item.as_posix()):
                    relative = path.relative_to(bundle_dir).as_posix()
                    archive_name = f"{root_name}/{relative}"
                    if path.is_dir():
                        _add_directory(tar, archive_name)
                    elif path.is_file():
                        data = path.read_bytes()
                        info = _tar_info(archive_name, mode=0o644)
                        info.size = len(data)
                        tar.addfile(info, io.BytesIO(data))
                    else:
                        raise ValueError(f"bundle contains unsupported file type: {relative}")


def _add_directory(tar: tarfile.TarFile, name: str) -> None:
    info = _tar_info(name.rstrip("/") + "/", mode=0o755)
    info.type = tarfile.DIRTYPE
    tar.addfile(info)


def _tar_info(name: str, *, mode: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.mode = mode
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    return info


def _file_records(root: Path) -> list[dict[str, Any]]:
    return [
        {
            "path": path.relative_to(root).as_posix(),
            "sha256": sha256_file(path),
            "size": path.stat().st_size,
        }
        for path in sorted(root.rglob("*"), key=lambda item: item.as_posix())
        if path.is_file() and path.name != "SHA256SUMS"
    ]


def _assert_sanitized(root: Path) -> None:
    forbidden_names = {".env", ".envrc", "config.json", "settings.json"}
    for path in root.rglob("*"):
        if path.is_file() and path.name in forbidden_names:
            raise ValueError(f"forbidden configuration file in bundle: {path.name}")
        if not path.is_file() or path.suffix.lower() == ".csv":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for marker in FORBIDDEN_TEXT:
            if marker in text:
                raise ValueError(f"forbidden local/provider marker in {path}: {marker}")


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def _catalog_row(task: dict[str, Any]) -> dict[str, Any]:
    input_context = task.get("input_context", {})
    context = input_context.get("context") or input_context.get("fixed_context") or {}
    objective = next(
        (
            line.removeprefix("Business intent:").strip()
            for line in str(task["question"]).splitlines()
            if line.startswith("Business intent:")
        ),
        "",
    )
    focus = next(
        (
            value
            for value in (
                "relative-strength",
                "relative-change",
                "overall-strength",
                "change",
            )
            if value in objective
        ),
        "other",
    )
    dataset = str(input_context.get("source_dataset", "recruit"))
    signal = {
        "bdg2": "building electricity and weather",
        "walmart": "markdown and store-department sales",
        "m5": "item demand, price, and revenue",
        "favorita": "promotion, transactions, and sales",
    }.get(
        dataset,
        (
            "cross-platform booking and realized-demand"
            if "cross-platform booking and realized-demand" in objective
            else "booking and realized-demand"
        ),
    )
    qualifiers = [
        value
        for value in (
            "calendar-aligned",
            "lag-adjusted",
            "support-aware",
            "multi-level summarized-evidence",
            "summarized-evidence",
            "calendar-context",
            "sustained-pattern",
        )
        if value in objective
    ]
    if "multi-level summarized-evidence" in qualifiers:
        qualifiers.remove("summarized-evidence")
    return {
        "task_id": task["task_id"],
        "source_dataset": dataset,
        "genre": context.get("genre"),
        "window_start": context.get("window_start"),
        "window_end": context.get("window_end"),
        "analysis_context": context,
        "input_roles": [Path(value).stem for value in task["input_files"]],
        "visible_objective": objective,
        "analysis_focus": focus,
        "signal_scope": signal,
        "visible_qualifiers": qualifiers,
    }


def _csv_summary(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        row_count = 0
        dates: list[str] = []
        for row in reader:
            row_count += 1
            for name in ("event_date", "date", "timestamp"):
                if row.get(name):
                    dates.append(row[name])
                    break
    return {
        "row_count": row_count,
        "columns": list(reader.fieldnames or []),
        "event_date_min": min(dates) if dates else None,
        "event_date_max": max(dates) if dates else None,
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def _readme(
    task_count: int,
    catalog_rows: list[dict[str, Any]],
    dataset_summary: dict[str, dict[str, Any]],
) -> str:
    total_rows = sum(row["row_count"] for row in dataset_summary.values())
    dataset_counts = Counter(str(row["source_dataset"]) for row in catalog_rows)
    genre_counts = Counter(str(row["genre"]) for row in catalog_rows)
    focus_counts = Counter(str(row["analysis_focus"]) for row in catalog_rows)
    signal_counts = Counter(str(row["signal_scope"]) for row in catalog_rows)
    genre_text = ", ".join(f"{name}={count}" for name, count in genre_counts.items())
    focus_text = ", ".join(f"{name}={count}" for name, count in focus_counts.items())
    signal_text = ", ".join(f"{name}={count}" for name, count in signal_counts.items())
    dataset_text = ", ".join(
        f"{name}={count}" for name, count in sorted(dataset_counts.items())
    )
    answer_example = json.dumps(
        {
            "task_id": "public_mtts:v3exp:...",
            "final_answer": json.dumps(
                {
                    "decision": "...",
                    "metric_definition": "...",
                    "temporal_scope": "...",
                    "evidence": ["...", "..."],
                    "uncertainties": ["..."],
                },
                separators=(",", ":"),
            ),
        },
        separators=(",", ":"),
    )
    return f"""# Generator v3 P2 Intent-only Colleague Bundle

这个包包含 {task_count} 道固定的 `P2_intent_only` development tasks 和它们实际可见的
logical CSV views。每条 `tasks.jsonl` 记录只引用该题允许使用的文件子集；dataset 分布为
`{dataset_text}`。

全部可见 CSV 共 `{total_rows:,}` 行。业务域可能包括 restaurant operations、building energy、
retail demand / markdown、item-level sales / price，以及 grocery promotion / transactions。
若 cohort 含 Recruit，genre 分布为 `{genre_text}`；analysis focus 为 `{focus_text}`；signal scope
为 `{signal_text}`。`dataset_summary.json` 给出每张表的行数、columns、日期范围和 SHA256，
`task_catalog.jsonl` 给出逐题 dataset、analysis context、input roles 和 agent-visible taxonomy。

## 边界

包内没有 hidden gold、gold program、历史 baseline answers/scores、human audit labels、skills、
provider config、API credentials、本地 workspace/session 或绝对路径。它适合独立跑 baseline 和
skill experiments，但结果只能称为 development evaluation，不自动升级为 formal stable-hard。

## 1. 验证文件

```bash
python3 verify.py
```

## 2. 运行任务

使用 `tasks.jsonl`，或逐题读取 `tasks/<opaque-id>.md`。把任务列出的 CSV 放入 agent workspace，
要求最终回答为一个 raw JSON object。收集为 `answers.jsonl`：

```json
{answer_example}
```

`answers.template.jsonl` 已列出全部 task IDs。每个 run 应保存独立 run ID、model、skill profile、
timeout、并发、answers 和日志；不要覆盖 no-skill baseline。

## 3. Deterministic check 与 LLM request preparation

```bash
python3 evaluator/evaluate.py prepare \\
  --tasks tasks.jsonl \\
  --answers answers.jsonl \\
  --deterministic-out deterministic.jsonl \\
  --judge-requests judge_requests.jsonl
```

通过 contract 的每个答案会生成 3 个 provider-neutral requests。`judge_requests.jsonl` 已包含
`messages`、`response_schema`、`temperature` 和 `max_tokens`。由你自己的 adapter 调用任意支持
structured output 的 LLM；不要把 credentials 写进 bundle。回填 `judge_responses.jsonl`：

```json
{{"request_id":"...","scores":{{"intent_alignment":2,"metric_operationality":2,"temporal_coherence":1,"evidence_support":2,"uncertainty_handling":1}},"rationale":"...","model":"optional-model-label","usage":{{}}}}
```

## 4. 聚合评分

```bash
python3 evaluator/evaluate.py finalize \\
  --deterministic deterministic.jsonl \\
  --judge-responses judge_responses.jsonl \\
  --out scores.jsonl
```

Evaluator 对五个维度分别取 3 次评分的 median。没有独立 source-grounded audit 时，semantic
triage 通过也只能是 `needs_review`，不能 final `pass`。

如果已有完整 blind audit labels，可追加：

```bash
python3 evaluator/evaluate.py finalize \\
  --deterministic deterministic.jsonl \\
  --judge-responses judge_responses.jsonl \\
  --human-audits human_audits.jsonl \\
  --out final_scores.jsonl
```

Human auditor 必须读取对应 source CSV，且不能看到 hidden gold、其他 reviewer labels 或期望结果。
只有 deterministic contract、semantic triage、human rubric 全部通过并且
`factual_evidence_status=verified` 才会 final `pass`。
"""


def _data_notice() -> str:
    return """# Data Notice

The CSV files are agent-visible logical views derived from the upstream datasets named in the
task catalog. This bundle is intended for internal research transfer only. In particular,
competition-derived Walmart, M5, Favorita, or Recruit rows must not be republished until their
upstream redistribution terms have been reviewed. Recipients are responsible for confirming
that their use and any further redistribution comply with those terms. The package does not
contain hidden benchmark gold or private user data.
"""


def _verify_script() -> str:
    return '''from pathlib import Path
import hashlib

root = Path(__file__).resolve().parent
errors = []
for line in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
    expected, relative = line.split("  ", 1)
    path = root / relative
    if not path.is_file():
        errors.append(f"missing: {relative}")
        continue
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected:
        errors.append(f"hash mismatch: {relative}")
if errors:
    raise SystemExit("\\n".join(errors))
print("bundle verification passed")
'''


def main() -> int:
    parser = argparse.ArgumentParser(description="Export a sanitized P2 colleague bundle")
    parser.add_argument("--agent-tasks", type=Path, required=True)
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--cohort-manifest", type=Path, required=True)
    parser.add_argument("--p2-manifest", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--expected-count", type=int, default=50)
    args = parser.parse_args()
    manifest = export_bundle(
        agent_tasks_path=args.agent_tasks,
        input_root=args.input_root,
        cohort_manifest_path=args.cohort_manifest,
        p2_manifest_path=args.p2_manifest,
        out_dir=args.out_dir,
        expected_count=args.expected_count,
    )
    if args.archive:
        create_deterministic_archive(args.out_dir, args.archive)
    print(
        f"exported {manifest['task_count']} tasks; "
        f"identity={manifest['identity_sha256']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
