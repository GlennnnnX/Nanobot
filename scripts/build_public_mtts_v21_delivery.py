#!/usr/bin/env python3
"""Build the review-oriented Public MTTS v2.1 task-library delivery package."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path


TRACK_ORDER = (
    "stable-hard",
    "near-stable",
    "budget-hard",
    "contract-stress",
    "easy-control",
)

TRACK_LABELS = {
    "stable-hard": "严格稳定难题",
    "near-stable": "接近稳定难题",
    "budget-hard": "预算与收敛压力",
    "contract-stress": "输出契约压力",
    "easy-control": "正确率回归对照",
}

TRACK_PURPOSE = {
    "stable-hard": "用于主要 hardness 与 skill improvement 结论；满足 reasoning-only stable-hard gate。",
    "near-stable": "用于观察 skill 能否把不稳定表现变稳定；不计入 strict headline。",
    "budget-hard": "用于测 completion rate、duration、tool calls 与重复循环；timeout 不直接算 reasoning error。",
    "contract-stress": "用于测 raw JSON 与 structured-output reliability；不支撑时序推理难度结论。",
    "easy-control": "用于防止 intervention 提升难题表现却破坏原本能答对的题。",
}

REDISTRIBUTION_STATUS = {
    "bdg2": "CC_BY_SA_4_0_attribution_required",
    "rel_stack": "CC_BY_SA_4_0_attribution_required",
    "recruit": "do_not_commit_raw_or_materialized_rows_until_rules_review",
    "walmart": "internal_only_do_not_commit_raw_or_materialized_rows",
    "favorita": "user_provided_kaggle_competition_data_not_redistributed",
}

FAMILY_LABELS = {
    "recruit_cross_platform_disagreement": "跨平台预约分歧",
    "recruit_holiday_genre_leadtime_cascade": "节假日与预约提前量级联",
    "bdg2_post_shock_load_deviation": "天气冲击后负载偏离",
    "bdg2_temperature_matched_load_shape_divergence": "温度匹配负载形态分歧",
    "bdg2_weather_shock_recovery_cascade": "天气冲击恢复级联",
    "rel_stack_ordered_lifecycle": "有序生命周期",
    "rel_stack_competing_outcome": "竞争结果",
    "walmart_markdown_delayed_rebound_cascade": "降价后的延迟反弹",
    "favorita_promotion_transaction_cascade": "促销与交易级联",
}

STATIC_STABLE = {
    "public_mtts:v2:static:0f70e7c88a155d27cdde7771",
    "public_mtts:v2:static:1154c353e6ed48ade611e1b2",
    "public_mtts:v2:static:2664fd37a7d0152bca126ba6",
    "public_mtts:v2:static:55ca2c910fadbf34648d2d1a",
    "public_mtts:v2:static:6b6cea9a31102ca60445b828",
    "public_mtts:v2:static:6f50016a90b02bcf9c9f980e",
    "public_mtts:v2:static:9f5429e7341e9f0b5ca26400",
    "public_mtts:v2:static:c6630dc9b9ccf48b362801ae",
    "public_mtts:v2:static:f6e3724c10554967bd9614d9",
    "public_mtts:v2:static:f9e6fae5de802881408c6558",
}

FAVORITA_STABLE = {
    "public_mtts:v2:3553195a732cb792f4f0e66a",
    "public_mtts:v2:4f15d13f08473406658a8314",
    "public_mtts:v2:878e69256635da850607e4fc",
    "public_mtts:v2:fd30dc016e61ed828d55c75f",
}

NEAR_STABLE = {
    "public_mtts:v2:static:dc20f4687ee0f64814e6868b",
    "public_mtts:v2:static:911c3e1e72e3bef7eb7a5613",
}

BUDGET_HARD = {
    "public_mtts:v2:static:6634d4e1dacb3ddabf73c1dd",
    "public_mtts:v2:static:72450b993042e62f3345dd38",
}

CONTRACT_STRESS = {
    "public_mtts:v2:static:fdb6a66c32364f0678dd6235",
    "public_mtts:v2:static:ce3ff699f4c9643c7f0e6f39",
    "public_mtts:v2:static:e8a644497aedbaccd9bed552",
}

STARTER_EASY = {
    "public_mtts:v2:static:eb62d885a853e48a44d502ff",
    "public_mtts:v2:static:40d2423f774776379a1b2745",
    "public_mtts:v2:static:fb5a631950bab0524f147d46",
    "public_mtts:v2:static:7986c69b27eafb015ca3cae2",
    "public_mtts:v2:static:3026bbe10eea3c85ab33e2fb",
    "public_mtts:v2:static:402aaf26b142556058e40431",
    "public_mtts:v2:static:d2ef3a8f33c81dcc15cd8d3f",
    "public_mtts:v2:static:014c23a1e81a5a18a14fe566",
}


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def index_by_task(rows: list[dict]) -> dict[str, dict]:
    return {row["task_id"]: row for row in rows}


def track_for(task_id: str) -> str:
    if task_id in STATIC_STABLE or task_id in FAVORITA_STABLE:
        return "stable-hard"
    if task_id in NEAR_STABLE:
        return "near-stable"
    if task_id in BUDGET_HARD:
        return "budget-hard"
    if task_id in CONTRACT_STRESS:
        return "contract-stress"
    return "easy-control"


def compact_attempt(result: dict, score: dict | None, artifact: str) -> dict:
    timeout = result.get("timeout_diagnostics") or {}
    return {
        "task_id": result["task_id"],
        "run_id": result.get("run_id"),
        "artifact": artifact,
        "run_status": result.get("run_status"),
        "run_error": result.get("run_error"),
        "duration_s": result.get("duration_s"),
        "timed_out": bool(result.get("timed_out")),
        "tool_call_count": timeout.get("logged_tool_call_count"),
        "timeout_classification": timeout.get("classification"),
        "score_status": score.get("status") if score else None,
        "failure_type": score.get("failure_type") if score else None,
        "failure_types": score.get("failure_types", []) if score else [],
        "failures": score.get("failures", []) if score else [],
        "reason": score.get("reason") if score else None,
        "model_output": result.get("final_answer", ""),
        "manifest_identity_sha256": result.get("manifest_identity_sha256"),
        "prompt_sha256": result.get("prompt_sha256"),
    }


def compact_gold_answer(gold: dict) -> dict:
    """Reconstruct the exact agent-facing answer shape from scorer expectations."""
    answer: dict = {}
    spec = gold.get("gold_answer", {})
    for item in spec.get("exact_answers", []):
        answer[item["path"]] = item["expected"]
    for item in spec.get("numeric_answers", []):
        answer[item["path"]] = item["expected"]
    for item in spec.get("temporal", {}).get("windows", []):
        answer[item["path"]] = {
            "start": item["expected_start"],
            "end": item["expected_end"],
        }
    return answer


def collect_attempts(run_dirs: list[Path], allowed_ids: set[str]) -> list[dict]:
    attempts: list[dict] = []
    seen: set[tuple[str, str | None, str]] = set()
    for run_dir in run_dirs:
        results_path = run_dir / "results.jsonl"
        if not results_path.exists():
            continue
        scores_path = run_dir / "scores.jsonl"
        scores = index_by_task(read_jsonl(scores_path)) if scores_path.exists() else {}
        for result in read_jsonl(results_path):
            if result["task_id"] not in allowed_ids:
                continue
            key = (result["task_id"], result.get("run_id"), str(run_dir))
            if key in seen:
                continue
            seen.add(key)
            attempts.append(compact_attempt(result, scores.get(result["task_id"]), str(run_dir)))
    return sorted(attempts, key=lambda row: (row["task_id"], row.get("run_id") or "", row["artifact"]))


def write_audit_checklist(path: Path, tasks: list[dict], gold: dict[str, dict]) -> None:
    if path.exists():
        with path.open(encoding="utf-8", newline="") as handle:
            existing = list(csv.DictReader(handle))
        if {row.get("task_id") for row in existing} == {
            task["task_id"] for task in tasks
        }:
            return
    columns = [
        "task_id", "dataset", "family", "variant_kind",
        "question_schema_consistent", "question_oracle_equivalent", "blind_recompute_match",
        "gold_leakage_absent", "grain_and_join_valid", "context_and_candidates_valid",
        "winner_runner_up_verified", "checkpoint_arithmetic_verified",
        "boundary_and_tiebreak_verified", "dual_oracle_valid", "table_necessity_valid",
        "metamorphic_relation_valid", "causal_wording_valid", "reviewer",
        "human_review_status", "notes",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for task in tasks:
            task_gold = gold[task["task_id"]]
            provenance = task_gold.get("provenance", {})
            row = {column: "pending" for column in columns[4:17]}
            row.update({
                "task_id": task["task_id"],
                "dataset": provenance.get("dataset") or task.get("input_context", {}).get("source_dataset"),
                "family": task_gold.get("gold_program", {}).get("family") or provenance.get("family"),
                "variant_kind": provenance.get("variant_kind", "base"),
                "reviewer": "",
                "human_review_status": "pending",
                "notes": "",
            })
            writer.writerow(row)


def render_fragment(catalog: list[dict], path: Path) -> None:
    embedded = json.dumps(catalog, ensure_ascii=False).replace("</", "<\\/")
    track_counts = Counter(row["track"] for row in catalog)
    family_counts = Counter(row["family"] for row in catalog)
    maximum = max(track_counts.values())
    starter_count = sum(row["in_starter_suite"] for row in catalog)
    starter_easy_count = sum(
        row["track"] == "easy-control" and row["in_starter_suite"]
        for row in catalog
    )
    zero_of_three_count = sum(
        row["track"] == "stable-hard" and row["evidence_summary"].startswith("0/3")
        for row in catalog
    )
    one_of_three_count = track_counts["stable-hard"] - zero_of_three_count
    bars = []
    for track in TRACK_ORDER:
        width = 100 * track_counts[track] / maximum
        bars.append(
            f'<button class="ptl-bar btn" type="button" data-track="{track}" '
            f'aria-pressed="false"><span>{html.escape(TRACK_LABELS[track])}</span>'
            f'<span class="ptl-track"><span style="width:{width:.2f}%"></span></span>'
            f'<strong>{track_counts[track]}</strong></button>'
        )
    family_options = "".join(
        f'<option value="{html.escape(family)}">{html.escape(FAMILY_LABELS.get(family, family))} · {count}</option>'
        for family, count in sorted(family_counts.items())
    )
    fragment = f'''<div id="public-mtts-library">
  <style>
    #public-mtts-library {{ color: var(--foreground); }}
    #public-mtts-library .ptl-stats {{ margin-bottom: 1rem; }}
    #public-mtts-library .ptl-bars {{ display: grid; gap: .45rem; margin: 1rem 0; }}
    #public-mtts-library .ptl-bar {{ display: grid; grid-template-columns: minmax(10rem, 1fr) minmax(8rem, 2.2fr) 2rem; align-items: center; gap: .75rem; width: 100%; text-align: left; }}
    #public-mtts-library .ptl-track {{ height: .7rem; background: var(--muted); overflow: hidden; border-radius: 999px; }}
    #public-mtts-library .ptl-track > span {{ display: block; height: 100%; background: var(--viz-series-1); }}
    #public-mtts-library .ptl-layout {{ display: grid; grid-template-columns: 1fr; gap: .75rem; align-items: start; }}
    #public-mtts-library .ptl-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(2.35rem, 1fr)); gap: .35rem; }}
    #public-mtts-library .ptl-tile {{ min-height: 2.35rem; padding: .3rem; }}
    #public-mtts-library .ptl-detail {{ min-height: 16rem; }}
    #public-mtts-library .ptl-meta {{ display: flex; flex-wrap: wrap; gap: .4rem; margin: .5rem 0; }}
    #public-mtts-library .ptl-question {{ max-height: 12rem; overflow: auto; white-space: pre-wrap; }}
    #public-mtts-library .ptl-compare {{ display: grid; grid-template-columns: 1fr 1fr; gap: .65rem; margin-top: .75rem; }}
    #public-mtts-library .ptl-answer {{ min-width: 0; padding: .65rem; background: var(--muted); border-radius: var(--radius-lg); }}
    #public-mtts-library .ptl-answer pre {{ margin: .35rem 0 0; white-space: pre-wrap; overflow-wrap: anywhere; font-size: var(--font-size-small); }}
    #public-mtts-library .ptl-attempts {{ display: grid; gap: .5rem; margin-top: .75rem; }}
    #public-mtts-library .ptl-attempt summary {{ display: flex; flex-wrap: wrap; gap: .45rem; align-items: center; cursor: pointer; }}
    #public-mtts-library .ptl-failures {{ margin: .5rem 0 0; padding-left: 1.2rem; }}
    #public-mtts-library .ptl-empty {{ color: var(--muted-foreground); }}
    @media (max-width: 620px) {{
      #public-mtts-library .ptl-bar {{ grid-template-columns: 1fr 2rem; }}
      #public-mtts-library .ptl-track {{ grid-column: 1 / -1; grid-row: 2; }}
      #public-mtts-library .ptl-compare {{ grid-template-columns: 1fr; }}
    }}
  </style>
  <div class="viz-grid ptl-stats" aria-label="题库摘要">
    <div class="card viz-stat"><span class="text-muted">完整 catalog</span><span class="viz-stat-value">{len(catalog)}</span><span class="text-small">5 个互斥 tracks</span></div>
    <div class="card viz-stat"><span class="text-muted">严格 stable-hard</span><span class="viz-stat-value">{track_counts['stable-hard']}</span><span class="text-small">{zero_of_three_count} 条 0/3 pass，{one_of_three_count} 条 1/3 pass</span></div>
    <div class="card viz-stat"><span class="text-muted">Starter suite</span><span class="viz-stat-value">{starter_count}</span><span class="text-small">{track_counts['stable-hard']} + 2 + 2 + 3 + {starter_easy_count} controls</span></div>
  </div>
  <div class="ptl-bars" aria-label="按 track 分布">{''.join(bars)}</div>
  <div class="viz-controls">
    <label class="form-label">Family
      <select id="ptl-family" class="form-select"><option value="">全部 family</option>{family_options}</select>
    </label>
    <label class="form-check"><input id="ptl-starter" class="form-check-input" type="checkbox"><span class="form-check-label">只看 {starter_count} 条 starter suite</span></label>
  </div>
  <div class="ptl-layout">
    <section aria-label="题目网格"><p id="ptl-count" class="text-small text-muted"></p><div id="ptl-grid" class="ptl-grid"></div></section>
    <section id="ptl-detail" class="card ptl-detail" aria-live="polite"></section>
  </div>
  <script type="application/json" id="ptl-data">{embedded}</script>
  <script>
    (() => {{
      const root = document.getElementById('public-mtts-library');
      const data = JSON.parse(root.querySelector('#ptl-data').textContent);
      const grid = root.querySelector('#ptl-grid');
      const detail = root.querySelector('#ptl-detail');
      const count = root.querySelector('#ptl-count');
      const family = root.querySelector('#ptl-family');
      const starter = root.querySelector('#ptl-starter');
      const trackButtons = [...root.querySelectorAll('[data-track]')];
      let selectedTrack = '';
      let selectedId = data[0].task_id;
      const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, char => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}}[char]));
      const prettyJson = value => {{
        if (!value) return '（没有 final answer）';
        try {{ return JSON.stringify(typeof value === 'string' ? JSON.parse(value) : value, null, 2); }}
        catch {{ return String(value); }}
      }};
      const statusLabel = attempt => attempt.score_status === 'pass' ? 'PASS' : (attempt.timed_out ? 'TIMEOUT' : 'FAIL');
      const failureList = attempt => {{
        if (attempt.failures?.length) return `<ul class="ptl-failures">${{attempt.failures.map(failure => `<li><code>${{escapeHtml(failure.path)}}</code>：${{escapeHtml(failure.reason)}}</li>`).join('')}}</ul>`;
        return `<p class="text-small">${{escapeHtml(attempt.reason || attempt.run_error || '没有 scorer 诊断。')}}</p>`;
      }};
      function visibleRows() {{
        return data.filter(row => (!selectedTrack || row.track === selectedTrack) && (!family.value || row.family === family.value) && (!starter.checked || row.in_starter_suite));
      }}
      function show(row) {{
        selectedId = row.task_id;
        const attempts = row.attempts.map((attempt, index) => `<details class="ptl-attempt card" ${{index === 0 ? 'open' : ''}}>
          <summary><strong>Run ${{index + 1}}</strong><span class="viz-badge">${{statusLabel(attempt)}}</span><code>${{escapeHtml(attempt.failure_type || attempt.run_error || 'matched')}}</code><span class="text-small">${{Number(attempt.duration_s || 0).toFixed(1)}}s</span></summary>
          <div class="ptl-compare">
            <div class="ptl-answer"><strong>Gold answer</strong><pre>${{escapeHtml(prettyJson(row.gold_answer))}}</pre></div>
            <div class="ptl-answer"><strong>Model output</strong><pre>${{escapeHtml(prettyJson(attempt.model_output))}}</pre></div>
          </div>
          <p class="text-small"><strong>为什么判错：</strong> ${{escapeHtml(attempt.reason || (attempt.score_status === 'pass' ? '所有 strict scorer checks 均匹配。' : attempt.run_error || '无有效 final answer。'))}}</p>
          ${{failureList(attempt)}}
        </details>`).join('');
        detail.innerHTML = `<h3>${{escapeHtml(row.family_label)}}</h3>
          <code>${{escapeHtml(row.task_id)}}</code>
          <div class="ptl-meta"><span class="viz-badge">${{escapeHtml(row.track_label)}}</span><span class="viz-badge">${{escapeHtml(row.dataset)}}</span><span class="viz-badge">${{row.in_starter_suite ? 'starter' : 'catalog only'}}</span><span class="viz-badge">${{escapeHtml(row.human_review_status)}}</span></div>
          <p>${{escapeHtml(row.track_purpose)}}</p>
          <p class="text-small"><strong>Evidence:</strong> ${{escapeHtml(row.evidence_summary)}}</p>
          <details><summary>查看完整题面</summary><p class="ptl-question text-small">${{escapeHtml(row.question)}}</p></details>
          <div class="ptl-attempts">${{attempts || '<p class="ptl-empty">没有已收集的 baseline run。</p>'}}</div>`;
      }}
      function render() {{
        const rows = visibleRows();
        count.textContent = `显示 ${{rows.length}} / ${{data.length}} 条；点击编号查看题面和证据口径。`;
        grid.replaceChildren();
        const selected = rows.find(row => row.task_id === selectedId) || rows[0];
        if (selected) selectedId = selected.task_id;
        rows.forEach((row, index) => {{
          const button = document.createElement('button');
          button.type = 'button';
          button.className = 'btn viz-tile ptl-tile';
          button.textContent = String(index + 1);
          button.setAttribute('aria-label', `${{row.track_label}}，${{row.family_label}}，${{row.task_id}}`);
          button.setAttribute('aria-pressed', String(row.task_id === selectedId));
          button.addEventListener('click', () => {{ show(row); render(); }});
          grid.appendChild(button);
        }});
        if (!rows.length) {{
          detail.innerHTML = '<p class="ptl-empty">当前组合没有题目。</p>';
        }} else {{
          show(selected);
        }}
      }}
      trackButtons.forEach(button => button.addEventListener('click', () => {{
        selectedTrack = selectedTrack === button.dataset.track ? '' : button.dataset.track;
        trackButtons.forEach(item => item.setAttribute('aria-pressed', String(item.dataset.track === selectedTrack)));
        render();
      }}));
      family.addEventListener('change', render);
      starter.addEventListener('change', render);
      render();
    }})();
  </script>
</div>
'''
    path.write_text(fragment, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--static-root", type=Path, default=Path("/private/tmp/public_mtts_static44_complete_working_20260713"))
    parser.add_argument("--favorita-root", type=Path, default=Path("/private/tmp/public_mtts_v21_candidate_20260711_e"))
    parser.add_argument("--favorita-evidence-root", type=Path, default=Path("/private/tmp/public_mtts_v21_favorita3_frozen_b5d2cf62_20260713"))
    parser.add_argument("--favorita-completion-root", type=Path, default=Path("/private/tmp/public_mtts_v21_favorita4_completion_20260713"))
    parser.add_argument("--static-repeat-root", type=Path, default=Path("/private/tmp/public_mtts_static40_reasoning_repeats_970cfdd2_20260713"))
    parser.add_argument("--new-repeat-root", type=Path, default=Path("/private/tmp/public_mtts_static43_new3_repeats_working_20260713"))
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--fragment", type=Path, required=True)
    args = parser.parse_args()

    output = args.output_root
    evidence_dir = output / "evidence"
    metamorphic_dir = output / "metamorphic"
    output.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(exist_ok=True)
    metamorphic_dir.mkdir(exist_ok=True)
    args.fragment.parent.mkdir(parents=True, exist_ok=True)

    static_tasks = read_jsonl(args.static_root / "agent_tasks.jsonl")
    static_gold = read_jsonl(args.static_root / "gold_key.jsonl")
    favorita_tasks_all = index_by_task(read_jsonl(args.favorita_root / "agent_tasks.jsonl"))
    favorita_gold_all = index_by_task(read_jsonl(args.favorita_root / "gold_key.jsonl"))
    favorita_tasks = [favorita_tasks_all[task_id] for task_id in sorted(FAVORITA_STABLE)]
    favorita_gold = [favorita_gold_all[task_id] for task_id in sorted(FAVORITA_STABLE)]
    tasks = static_tasks + favorita_tasks
    gold_rows = static_gold + favorita_gold
    task_index = index_by_task(tasks)
    gold_index = index_by_task(gold_rows)
    all_ids = set(task_index)
    audit_path = output / "human_audit_checklist.csv"
    audit_by_id: dict[str, dict[str, str]] = {}
    if audit_path.exists():
        with audit_path.open(encoding="utf-8", newline="") as handle:
            audit_by_id = {
                row["task_id"]: row for row in csv.DictReader(handle)
            }

    if len(static_tasks) != 44 or len(tasks) != 48:
        raise SystemExit(f"unexpected task counts: static={len(static_tasks)} total={len(tasks)}")
    classified = STATIC_STABLE | FAVORITA_STABLE | NEAR_STABLE | BUDGET_HARD | CONTRACT_STRESS
    if not classified <= all_ids:
        raise SystemExit(f"classified task ids missing from task sources: {sorted(classified - all_ids)}")

    stable_rows = (
        read_jsonl(args.new_repeat_root / "qualified_pool.jsonl")
        + read_jsonl(args.favorita_evidence_root / "stable_hard.jsonl")
        + read_jsonl(args.favorita_completion_root / "frozen" / "stable_hard.jsonl")
    )
    stable_by_id = index_by_task(stable_rows)
    if set(stable_by_id) != STATIC_STABLE | FAVORITA_STABLE:
        raise SystemExit("stable-hard evidence does not match the frozen 14-task set")

    run_dirs = [
        Path("/private/tmp/public_mtts_static40_nonwalmart_firstpass_serial_970cfdd2_20260713"),
        Path("/private/tmp/public_mtts_static40_walmart_firstpass_970cfdd2_20260713"),
        Path("/private/tmp/public_mtts_static43_new4_firstpass_working_20260713"),
        *(Path("/private/tmp/public_mtts_static44_completion_runs_20260713") / name for name in ("firstpass", "firstpass_valid", "firstpass_live")),
        *(args.static_repeat_root / name for name in ("r1", "r2", "r3", "r4_clean")),
        *(args.new_repeat_root / name for name in ("r1", "r2", "r3", "r4_contract_replacement")),
        *(args.favorita_evidence_root / name for name in ("r1", "r2", "r3", "r4_task1_replacement")),
        *(args.favorita_completion_root / name for name in ("r1", "r2", "r3", "r4")),
    ]
    attempts = collect_attempts(run_dirs, all_ids)
    attempts_by_id: dict[str, list[dict]] = defaultdict(list)
    for attempt in attempts:
        attempts_by_id[attempt["task_id"]].append(attempt)

    catalog = []
    for task_id in sorted(all_ids, key=lambda item: (TRACK_ORDER.index(track_for(item)), item)):
        task = task_index[task_id]
        gold = gold_index[task_id]
        provenance = gold.get("provenance", {})
        family = gold.get("gold_program", {}).get("family") or provenance.get("family")
        dataset = provenance.get("dataset") or task.get("input_context", {}).get("source_dataset")
        track = track_for(task_id)
        task_attempts = attempts_by_id.get(task_id, [])
        if track == "stable-hard":
            frozen = stable_by_id[task_id]
            evidence_summary = (
                f'{frozen["pass_count"]}/3 pass；{frozen["reasoning_failure_count"]} 次 admitted reasoning failures；'
                f'primary={frozen.get("primary_failure_type")}'
            )
        elif track == "near-stable" and task_id.endswith("dc20f4687ee0f64814e6868b"):
            evidence_summary = "2 次 selection_mismatch + 1 次 parse_mismatch；replacement 为 observable-trajectory timeout。"
        elif track == "near-stable":
            evidence_summary = "三次有效 repeat 为 2 pass / 1 selection_mismatch；另有一次 observable-trajectory timeout。"
        elif track == "budget-hard":
            timeout_attempt = next((row for row in task_attempts if row["timed_out"]), None)
            calls = timeout_attempt.get("tool_call_count") if timeout_attempt else None
            evidence_summary = f"600s timeout；timeout 前 {calls} 次已记录 tool calls。"
        elif track == "contract-stress":
            evidence_summary = "题目与 gold 有效；baseline final answer 未满足 raw JSON contract。"
        else:
            evidence_summary = "首轮 baseline strict pass；作为 intervention regression control。"
        catalog.append({
            "task_id": task_id,
            "track": track,
            "track_label": TRACK_LABELS[track],
            "track_purpose": TRACK_PURPOSE[track],
            "dataset": dataset,
            "family": family,
            "family_label": FAMILY_LABELS.get(family, family),
            "semantic_episode_key": provenance.get("semantic_episode_key") or provenance.get("semantic_task_group_id"),
            "question": task["question"],
            "input_file_count": len(task.get("input_files", [])),
            "expected_output_fields": list(task.get("expected_output_schema", {}).get("properties", {})),
            "gold_answer": compact_gold_answer(gold),
            "attempts": task_attempts,
            "evidence_summary": evidence_summary,
            "human_review_status": audit_by_id.get(task_id, {}).get(
                "human_review_status", "pending"
            ),
            "headline_eligible": track == "stable-hard" and False,
            "in_starter_suite": track != "easy-control" or task_id in STARTER_EASY,
        })

    counts = Counter(row["track"] for row in catalog)
    expected_counts = {"stable-hard": 14, "near-stable": 2, "budget-hard": 2, "contract-stress": 3, "easy-control": 27}
    if dict(counts) != expected_counts:
        raise SystemExit(f"unexpected track counts: {dict(counts)}")
    starter = [row for row in catalog if row["in_starter_suite"]]
    if len(starter) != 29:
        raise SystemExit(f"unexpected starter suite count: {len(starter)}")

    catalog_without_answers = [
        {key: value for key, value in row.items() if key not in {"gold_answer", "attempts"}}
        for row in catalog
    ]
    starter_without_answers = [row for row in catalog_without_answers if row["in_starter_suite"]]
    write_jsonl(output / "catalog.jsonl", catalog_without_answers)
    write_jsonl(output / "starter_suite.jsonl", starter_without_answers)
    write_jsonl(output / "agent_tasks.jsonl", [task_index[row["task_id"]] for row in catalog])
    write_jsonl(output / "gold_key.jsonl", [gold_index[row["task_id"]] for row in catalog])
    write_jsonl(output / "starter_agent_tasks.jsonl", [task_index[row["task_id"]] for row in starter])
    write_jsonl(output / "starter_gold_key.jsonl", [gold_index[row["task_id"]] for row in starter])
    input_manifest = []
    for row in catalog:
        task = task_index[row["task_id"]]
        tables = {
            table["name"]: table
            for table in task.get("input_context", {}).get("source_tables", [])
        }
        files = []
        for declared_path in task.get("input_files", []):
            name = Path(declared_path).name
            table = tables.get(name)
            if table is None or not isinstance(table.get("sha256"), str):
                raise SystemExit(f'{row["task_id"]}: missing hash metadata for {name}')
            files.append({
                "path": declared_path,
                "name": name,
                "sha256": table["sha256"],
                "bytes": table.get("size"),
            })
        input_manifest.append({
            "task_id": row["task_id"],
            "dataset": row["dataset"],
            "family": row["family"],
            "redistribution_status": REDISTRIBUTION_STATUS[row["dataset"]],
            "files": files,
        })
    write_jsonl(output / "input_manifest.jsonl", input_manifest)
    write_jsonl(evidence_dir / "stable_hard.jsonl", [stable_by_id[task_id] for task_id in sorted(stable_by_id)])
    write_jsonl(evidence_dir / "run_attempts.jsonl", attempts)
    capped_rows = read_jsonl(args.new_repeat_root / "capped_portfolio.jsonl")
    capped_rows.extend(stable_by_id[task_id] for task_id in sorted(FAVORITA_STABLE))
    if len(capped_rows) != 12:
        raise SystemExit(f"unexpected diversity-capped portfolio count: {len(capped_rows)}")
    write_jsonl(evidence_dir / "capped_portfolio.jsonl", capped_rows)
    shutil.copyfile(args.static_root / "validation_report.json", evidence_dir / "static_validation_report.json")
    shutil.copyfile(args.static_root / "generation_manifest.json", evidence_dir / "static_generation_manifest.json")
    shutil.copyfile(args.favorita_root / "generation_manifest.json", evidence_dir / "favorita_generation_manifest.json")
    shutil.copyfile(args.static_root / "metamorphic_agent_tasks.jsonl", metamorphic_dir / "agent_tasks.jsonl")
    shutil.copyfile(args.static_root / "metamorphic_gold_key.jsonl", metamorphic_dir / "gold_key.jsonl")
    write_audit_checklist(audit_path, tasks, gold_index)
    with (output / "catalog.csv").open("w", encoding="utf-8", newline="") as handle:
        fields = ["task_id", "track", "dataset", "family", "in_starter_suite", "human_review_status", "evidence_summary"]
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in catalog:
            writer.writerow({field: row[field] for field in fields})
    render_fragment(catalog, args.fragment)

    summary = {
        "schema_version": "public_mtts_v21_delivery_v1",
        "created_date": "2026-07-13",
        "status": "review_ready_diversity_complete_not_publishable",
        "task_count": len(catalog),
        "track_counts": {track: counts[track] for track in TRACK_ORDER},
        "starter_suite_count": len(starter),
        "starter_easy_control_count": sum(row["track"] == "easy-control" for row in starter),
        "family_count": len({row["family"] for row in catalog}),
        "dataset_count": len({row["dataset"] for row in catalog}),
        "human_review_status": (
            "completed_by_model_assisted_expert_audit"
            if catalog
            and all(
                row["human_review_status"]
                == "completed_by_model_assisted_expert_audit"
                for row in catalog
            )
            else "pending"
        ),
        "strict_portfolio_status": "GO_12_of_12_after_family_cap",
        "source_roots": {
            "static_generation": str(args.static_root),
            "favorita_generation": str(args.favorita_root),
            "static_repeat_evidence": str(args.static_repeat_root),
            "new_repeat_evidence": str(args.new_repeat_root),
            "favorita_repeat_evidence": str(args.favorita_evidence_root),
            "favorita_completion_evidence": str(args.favorita_completion_root),
        },
    }
    (output / "delivery_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    hash_targets = sorted(path for path in output.rglob("*") if path.is_file() and path.name not in {"SHA256SUMS", "delivery_manifest.json"})
    manifest = {
        "schema_version": "public_mtts_v21_delivery_manifest_v1",
        "files": [{"path": str(path.relative_to(output)), "sha256": sha256(path), "bytes": path.stat().st_size} for path in hash_targets],
    }
    (output / "delivery_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    checksum_paths = hash_targets + [output / "delivery_manifest.json"]
    (output / "SHA256SUMS").write_text("".join(f"{sha256(path)}  {path.relative_to(output)}\n" for path in checksum_paths), encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
