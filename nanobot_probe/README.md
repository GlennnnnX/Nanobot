# Nanobot Industrial Time-Series Probe

轻量实验目标：不做完整 benchmark，先快速暴露 nanobot agent 在工业多变量时序表格上的 failure modes。

## Files

- `industrial_timeseries_probe.csv`: 12-row synthetic industrial time-series table.
- `tasks_20.jsonl`: 20 selected tasks from the 100-prompt set, with `tier`, `skill_tags`, `gold_facts`, and expected `failure_modes`.
- `run_nanobot_probe.py`: runs the 20 prompts through `nanobot agent -m`.
- `analyze_probe_results.py`: produces a compact Markdown failure-mode report from JSONL outputs.

## Run

Use an existing Nanobot config:

```bash
python3 TimeSeries/nanobot_probe/run_nanobot_probe.py \
  --config /path/to/config.json \
  --workspace /Users/glenxin/Desktop/Nanobot/TimeSeries/nanobot_probe/workspace \
  --limit 20
```

Run selected cases:

```bash
python3 TimeSeries/nanobot_probe/run_nanobot_probe.py \
  --config /path/to/config.json \
  --ids T3-001,T3-006 \
  --inline-csv
```

Or let the runner generate a local config from env vars:

```bash
export OPENAI_API_KEY=...
python3 TimeSeries/nanobot_probe/run_nanobot_probe.py --provider openai --model gpt-4o --limit 20
```

Supported generated-config providers: `openai`, `anthropic`, `openrouter`, `volcengine`, `custom`.
For `custom`, set `CUSTOM_API_BASE`, optional `CUSTOM_API_KEY`, and pass `--model`.

The runner copies the CSV into `<workspace>/probe_input/` before each batch, so Nanobot file tools can read it even when `tools.restrictToWorkspace` is enabled.

## Analyze

```bash
python3 TimeSeries/nanobot_probe/analyze_probe_results.py \
  --results TimeSeries/nanobot_probe/results/latest/results.jsonl
```

## Current Local Blocker

As of 2026-06-29, this machine has no default `~/.nanobot/config.json`, no relevant API-key env vars, and no local Ollama/LM Studio server on `127.0.0.1:11434` or `127.0.0.1:1234`.
The experiment package is ready, but real Nanobot model runs need one provider configured first.
