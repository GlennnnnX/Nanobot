from __future__ import annotations

import html
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from hybrid_benchmark.io_utils import read_jsonl


_FINAL_ANSWER_RE = re.compile(r"(?im)^\s*[*_`~]*\s*final answer\s*[*_`~]*\s*:\s*[*_`~]*")

_TAXONOMY_NOTES = {
    "missing_final_answer": "agent 没有输出 final answer，属于 runner / agent control failure。",
    "empty_final_response": "Nanobot 返回 empty final response fallback；通常需要结合 stderr / trajectory 看空响应重试。",
    "empty_content_length_exhausted": "provider 返回空 visible content 且 finish_reason=length，通常是输出 token budget / reasoning budget 耗尽。",
    "format_contract_failure": "有可见答案，但不符合输出协议或缺少 contract。",
    "content_correct_needs_review": "free_form 自动评估不了，人工看可能是对的。",
    "content_wrong": "答案内容与 gold answer 或题目要求不一致。",
    "evidence_missing": "没有引用或使用输入证据。",
    "overlong_context_failure": "输入太长导致 agent 放弃或控制失败。",
}

_VISIBLE_SESSION_KEYS = {
    "_type",
    "arguments",
    "content",
    "created_at",
    "key",
    "latency_ms",
    "metadata",
    "name",
    "result",
    "role",
    "timestamp",
    "tool",
    "tool_call_id",
    "tool_calls",
    "tool_name",
    "updated_at",
}


def _escape(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _json_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)


def _score_by_task_id(scores: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(score.get("task_id")): score for score in scores if score.get("task_id")}


def _task_lookup(tasks: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for task in tasks:
        task_id = task.get("task_id")
        raw_id = task.get("id")
        source = task.get("source")
        if task_id:
            lookup[str(task_id)] = task
        if raw_id:
            lookup[str(raw_id)] = task
        if source and raw_id:
            lookup[f"{source}:{raw_id}"] = task
    return lookup


def _find_task(task_id: str, lookup: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if task_id in lookup:
        return lookup[task_id]
    if ":" in task_id:
        suffix = task_id.rsplit(":", 1)[1]
        return lookup.get(suffix, {})
    return {}


def _final_answer_payload(stdout: str) -> str:
    matches = list(_FINAL_ANSWER_RE.finditer(stdout))
    if not matches:
        return ""
    return stdout[matches[-1].end() :].strip()


def _answer_text(result: dict[str, Any]) -> str:
    final_answer = result.get("final_answer")
    if isinstance(final_answer, str) and final_answer.strip():
        return final_answer.strip()
    return _final_answer_payload(str(result.get("stdout") or ""))


def _normalize_option_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value).strip().lower())


def _matched_multiple_choice_option(text: str, options: list[Any]) -> str | None:
    normalized_text = _normalize_option_text(text).strip(" .。:：")
    matches = [
        _normalize_option_text(option)
        for option in options
        if _normalize_option_text(option) == normalized_text
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def _multiple_choice_content_taxonomy(stdout: str, task: dict[str, Any]) -> str:
    input_context = task.get("input_context") or {}
    options = input_context.get("options") or []
    question_type = _normalize_option_text(input_context.get("question_type"))
    if question_type not in {"multiple-choice", "multiple_choice"} or not isinstance(options, list):
        return ""
    observed = _matched_multiple_choice_option(stdout, options)
    expected = _normalize_option_text(task.get("gold_answer"))
    if observed is None or not expected:
        return ""
    if observed == expected:
        return "content_correct_needs_review"
    return "content_wrong"


def _suggest_taxonomy(result: dict[str, Any], score: dict[str, Any], task: dict[str, Any]) -> str:
    run_error = str(result.get("run_error") or "")
    run_status = str(result.get("run_status") or "")
    answer_text = _answer_text(result)
    score_status = str(score.get("status") or "")

    if run_error:
        return run_error
    if run_status and run_status != "ok":
        return "format_contract_failure"
    if str(result.get("stdout") or "") and not answer_text:
        return "format_contract_failure"
    content_taxonomy = _multiple_choice_content_taxonomy(answer_text, task)
    if content_taxonomy:
        return content_taxonomy
    if score_status == "needs_review":
        return "content_correct_needs_review"
    if score_status == "fail":
        return "content_wrong"
    return score_status or "needs_review"


def _counts(rows: list[dict[str, Any]], field: str) -> list[tuple[str, int]]:
    counts = Counter(str(row.get(field) or "none") for row in rows)
    return sorted(counts.items())


def _render_count_table(title: str, rows: list[tuple[str, int]]) -> str:
    body = "\n".join(
        f"<tr><td><code>{_escape(name)}</code></td><td>{count}</td></tr>"
        for name, count in rows
    )
    if not body:
        body = '<tr><td><code>none</code></td><td>0</td></tr>'
    return (
        f"<section class=\"panel\"><h2>{_escape(title)}</h2>"
        f"<table><thead><tr><th>name</th><th>count</th></tr></thead><tbody>{body}</tbody></table></section>"
    )


def _render_detail(title: str, content: Any, *, open_by_default: bool = False) -> str:
    text = _json_text(content)
    if not text:
        text = "未提供"
    open_attr = " open" if open_by_default else ""
    return (
        f"<details{open_attr}><summary>{_escape(title)}</summary>"
        f"<pre>{_escape(text)}</pre></details>"
    )


def _render_kv(label: str, value: Any) -> str:
    text = _json_text(value) or "未提供"
    return f"<div><dt>{_escape(label)}</dt><dd>{_escape(text)}</dd></div>"


def _render_session_rows(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "<p class=\"muted\">未找到对应 session JSONL。</p>"
    items = []
    for index, row in enumerate(rows, start=1):
        label = row.get("role") or row.get("_type") or "event"
        content = row.get("content")
        if not content:
            content = {
                key: value
                for key, value in row.items()
                if key in _VISIBLE_SESSION_KEYS and key != "content"
            }
        items.append(
            "<div class=\"message\">"
            f"<div class=\"message-label\">line {index} · <code>{_escape(label)}</code></div>"
            f"<pre>{_escape(_json_text(content))}</pre>"
            "</div>"
        )
    return "\n".join(items)


def _render_task_card(
    result: dict[str, Any],
    *,
    score: dict[str, Any],
    task: dict[str, Any],
    session_rows: list[dict[str, Any]],
) -> str:
    task_id = str(result.get("task_id") or "unknown")
    taxonomy = _suggest_taxonomy(result, score, task)
    stdout = str(result.get("stdout") or "")
    final_answer = _answer_text(result)
    if not final_answer:
        final_answer = "未检测到 Final answer: 行"
    question = task.get("question") or task.get("prompt") or ""
    gold_answer = task.get("gold_answer", task.get("answer", ""))
    input_context = task.get("input_context", {})
    run_status = str(result.get("run_status") or "unknown")
    score_status = str(score.get("status") or "missing")
    severity = "bad" if run_status != "ok" or score_status == "fail" else "warn"

    return (
        f"<article class=\"task-card {severity}\">"
        "<header>"
        f"<h3>{_escape(task_id)}</h3>"
        "<div class=\"badges\">"
        f"<span>Runner: <code>{_escape(run_status)}</code></span>"
        f"<span>run_error: <code>{_escape(result.get('run_error') or 'none')}</code></span>"
        f"<span>Evaluator: <code>{_escape(score_status)}</code></span>"
        f"<span>taxonomy: <code>{_escape(taxonomy)}</code></span>"
        "</div>"
        "</header>"
        "<dl class=\"meta-grid\">"
        f"{_render_kv('source', result.get('source', task.get('source', 'unknown')))}"
        f"{_render_kv('track', result.get('track', task.get('track', 'unknown')))}"
        f"{_render_kv('duration_s', result.get('duration_s', 'unknown'))}"
        f"{_render_kv('score reason', score.get('reason', ''))}"
        "</dl>"
        "<section class=\"review-block\">"
        "<h4>人工 review 重点</h4>"
        "<ul>"
        "<li>先判断 runner 是否正常产出，再判断答案内容是否对。</li>"
        f"<li>建议标签：<code>{_escape(taxonomy)}</code>，需要人工确认后落库。</li>"
        "<li>只 review visible prompt / visible assistant output / tool calls metadata，不追 hidden chain-of-thought。</li>"
        "</ul>"
        "</section>"
        "<div class=\"two-col\">"
        f"{_render_detail('Question', question, open_by_default=True)}"
        f"{_render_detail('Gold answer', gold_answer, open_by_default=True)}"
        "</div>"
        f"{_render_detail('Input context', input_context)}"
        f"{_render_detail('Model final answer', final_answer, open_by_default=True)}"
        f"{_render_detail('Stdout', stdout)}"
        f"{_render_detail('Stderr', result.get('stderr', ''))}"
        "<details open><summary>Trajectory</summary>"
        f"{_render_session_rows(session_rows)}"
        "</details>"
        "</article>"
    )


def load_session_rows(sessions_dir: Path | None) -> dict[str, list[dict[str, Any]]]:
    if sessions_dir is None or not sessions_dir.exists():
        return {}

    sessions: dict[str, list[dict[str, Any]]] = {}
    for path in sorted(sessions_dir.glob("*.jsonl")):
        rows = read_jsonl(path)
        task_id = ""
        for row in rows:
            key = str(row.get("key") or "")
            if key.startswith("hybrid:"):
                task_id = key[len("hybrid:") :]
                break
        if not task_id:
            task_id = path.stem.removeprefix("hybrid_")
        sessions[task_id] = rows
    return sessions


def build_review_report_html(
    *,
    results: list[dict[str, Any]],
    scores: list[dict[str, Any]],
    tasks: list[dict[str, Any]],
    sessions_by_task_id: dict[str, list[dict[str, Any]]],
    summary_markdown: str,
    results_path: str,
    scores_path: str,
    sessions_path: str | None,
) -> str:
    score_by_id = _score_by_task_id(scores)
    task_by_id = _task_lookup(tasks)
    task_cards = []
    for result in results:
        task_id = str(result.get("task_id") or "unknown")
        task_cards.append(
            _render_task_card(
                result,
                score=score_by_id.get(task_id, {}),
                task=_find_task(task_id, task_by_id),
                session_rows=sessions_by_task_id.get(task_id, []),
            )
        )

    taxonomy_rows = "\n".join(
        f"<tr><td><code>{_escape(tag)}</code></td><td>{_escape(note)}</td></tr>"
        for tag, note in _TAXONOMY_NOTES.items()
    )
    source_counts = _counts(results, "source")
    run_status_counts = _counts(results, "run_status")
    run_error_counts = _counts(results, "run_error")
    score_counts = _counts(scores, "status")

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Nanobot Benchmark Review Report</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #f7f8fb;
      --panel: #ffffff;
      --ink: #172033;
      --muted: #667085;
      --line: #d9dfeb;
      --accent: #1f7a62;
      --warn: #a15c07;
      --bad: #b42318;
      --code: #f1f4f8;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      line-height: 1.55;
    }}
    main {{ max-width: 1180px; margin: 0 auto; padding: 28px 20px 48px; }}
    h1, h2, h3, h4 {{ margin: 0; line-height: 1.25; }}
    h1 {{ font-size: 28px; }}
    h2 {{ font-size: 18px; margin-bottom: 12px; }}
    h3 {{ font-size: 17px; overflow-wrap: anywhere; }}
    h4 {{ font-size: 15px; margin-bottom: 8px; }}
    p {{ margin: 8px 0; }}
    code {{
      background: var(--code);
      border: 1px solid var(--line);
      border-radius: 4px;
      padding: 1px 5px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 0.92em;
    }}
    .topbar {{ margin-bottom: 18px; }}
    .subtle {{ color: var(--muted); max-width: 880px; }}
    .grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }}
    .panel, .task-card {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 16px;
      margin: 14px 0;
    }}
    .task-card.warn {{ border-left: 5px solid var(--warn); }}
    .task-card.bad {{ border-left: 5px solid var(--bad); }}
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ text-align: left; border-bottom: 1px solid var(--line); padding: 7px 8px; vertical-align: top; }}
    th:last-child, td:last-child {{ text-align: right; }}
    .taxonomy th:last-child, .taxonomy td:last-child {{ text-align: left; }}
    .badges {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }}
    .badges span {{
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 5px 7px;
      background: #fbfcfe;
    }}
    .meta-grid {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin: 14px 0; }}
    .meta-grid dt {{ color: var(--muted); font-size: 12px; }}
    .meta-grid dd {{ margin: 3px 0 0; overflow-wrap: anywhere; }}
    .review-block {{
      border: 1px solid #d5eadf;
      border-radius: 8px;
      background: #f1faf6;
      padding: 12px 14px;
      margin: 12px 0;
    }}
    .review-block ul {{ margin: 6px 0 0; padding-left: 20px; }}
    .two-col {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }}
    details {{
      border: 1px solid var(--line);
      border-radius: 8px;
      margin-top: 10px;
      background: #fcfdff;
    }}
    summary {{ cursor: pointer; padding: 9px 11px; font-weight: 650; }}
    pre {{
      margin: 0;
      padding: 11px;
      border-top: 1px solid var(--line);
      max-height: 420px;
      overflow: auto;
      white-space: pre-wrap;
      overflow-wrap: anywhere;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      background: #fbfcfe;
    }}
    .message {{ margin: 10px; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }}
    .message-label {{ padding: 8px 10px; color: var(--muted); background: #f6f8fb; }}
    .message pre {{ border-top: 1px solid var(--line); }}
    .muted {{ color: var(--muted); }}
    @media (max-width: 800px) {{
      main {{ padding: 20px 12px 36px; }}
      .grid, .two-col, .meta-grid {{ grid-template-columns: 1fr; }}
      .badges {{ gap: 6px; }}
    }}
  </style>
</head>
<body>
<main>
  <section class="topbar">
    <h1>Nanobot Benchmark Review Report</h1>
    <p class="subtle">生成时间 UTC: <code>{_escape(datetime.now(timezone.utc).isoformat())}</code></p>
  </section>

  <section class="panel">
    <h2>总览</h2>
    <dl class="meta-grid">
      {_render_kv("total_results", len(results))}
      {_render_kv("total_scores", len(scores))}
      {_render_kv("results", results_path)}
      {_render_kv("scores", scores_path)}
      {_render_kv("sessions", sessions_path or "未提供")}
    </dl>
  </section>

  <section class="grid">
    {_render_count_table("Source Counts", source_counts)}
    {_render_count_table("Run Status Counts", run_status_counts)}
    {_render_count_table("Run Error Counts", run_error_counts)}
    {_render_count_table("Score Counts", score_counts)}
  </section>

  <section class="panel taxonomy">
    <h2>Failure Taxonomy</h2>
    <table><thead><tr><th>tag</th><th>说明</th></tr></thead><tbody>{taxonomy_rows}</tbody></table>
  </section>

  <section>
    <h2>任务列表</h2>
    {''.join(task_cards) if task_cards else '<p class="muted">没有 result rows。</p>'}
  </section>

  <section class="panel">
    <h2>原始 Summary</h2>
    <pre>{_escape(summary_markdown or "未提供")}</pre>
  </section>
</main>
</body>
</html>
"""
