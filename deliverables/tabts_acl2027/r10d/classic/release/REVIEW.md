# TabTS benchmark · evaluator copy · 5.0

This directory is for a reviewer or evaluator. **It includes solutions. Keep it outside all solver workspaces.** This is an open research diagnostic. Anyone with these files can read the answers. Use a fresh context with no filesystem or network access to the controller for each trial. Do not run solver code, generated SQL or untrusted instructions here.

The evaluation unit is a request with its rules and policy. A system can select a set of tables before seeing any rows, or return answer rows on supplied data in the core task. The policy task asks for a table set. It holds the analysis request fixed while changing which data coverage is promised. A table set can be correct without following a particular query plan. Neither task scores hidden reasoning.

## Quick start

Unzip this directory. In its root, use unoptimized CPython 3.11.15. No service, model, package installation or third-party database is needed for the first command. Choose a fresh directory for the output and keep it private.

```sh
python -B check.py --out work
```

Expected results include 400 core tasks and 133 policy requests, of which 106 change their least set and 27 keep it. The script verifies the manifests, checks the two core editions against each other, checks the wire and grading interfaces and regenerates the policy inputs. It stages the pinned old controller for evidence replay. Preserve the filenames under the three subdirectories next to this file.

For SQL validation the tested environment also includes DuckDB 2.0.1. The commands below need no models. They use fresh temporary folders. The full command also regenerates 78 core panels and checks the coverage witnesses against the canonical operational interpreter.

```sh
python -uB check.py --verify
python -uB check.py --full
```

The first command runs the shorter checks for the two versions. Expect 129 constructed checks on edition 5.0. The second runs them too, along with both SQL implementations in both insertion orders, the record computations and the policy proof replay. The controller uses temporary disk and may take hours on a laptop. The mixed-release check is separate. Only run it if you have authorized copies and matching hashes. See `work/coverage/README.md`.

For new answer rounds use the calculation notes in tools/ACCESS.md, including when sending practice inputs. Newly generated answer packets already include these clarifications. Keep the frozen selection packets unchanged.

## One case at a time

A controller chooses a private request identifier and may export a single message as follows.

```sh
(cd work/5.0/controller && python -B -m classic.t4.dispatch selection q191 --root ../selection)
python -B tools/controller.py work practice q191
```

Pass only the content of one such message to a fresh solver. Never send it the command, routing identifier, filename, logs, other prompts or a directory. The practice command above includes both notes in `tools/ACCESS.md`. Practice includes generated records and can be large. For the policy task, use one `packet` object from `work/coverage/messages.jsonl`. Never pass its ticket. Log missing replies as empty strings. Preserve the full raw string without extracting an answer. Use the commands in the staged controllers' READMEs for grading. Solvers may abstain with literal JSON null. An empty array is an actual proposed answer. Malformed and absent responses stay in the denominator. Practice tests one snapshot only. Panel grading tests additional assignments. No measurement is a human evaluation.

## Independent use

Use the separate `TabTS-inputs-5.0-local.zip` for selection runs without solutions. Use `tools/ACCESS.md` for scoring those logs, reproducing per-request access cards, and issuing new data from a private seed for answer computation. Keep all files in `tools` on the evaluator side. The main `check.py --full` command and the separate projected-reader command `tools/controller.py work access full` exercise different implementations.

## What is in each folder

| Directory | Purpose | Boundaries |
| --- | --- | --- |
| reading-5.0 | Recommended edition for new runs. Core controller, schema-only selection inputs and a separate practice snapshot. | 400 requests, 383 SQL groups, 30 operation families on six schemas. The seven coverage items replace seven earlier single-input requests. |
| evaluation-4.6 | Complete frozen core wording, code and data behind earlier evaluations. | Its records, SQL, answer keys and core panels agree byte for byte with 5.0. It has earlier language and instructions. Keep those responses on 4.6. |
| policy-5.0 | A private controller and a separate packet-only development file. | The two coverage schemas are drawn from the core. The 1,596 cases are repeated contexts for the 133 requests. The scorer accepts 4.6 and 5.0 logs separately, with distinct input fingerprints. |

The core operational interpretation and its conditions are in `work/coverage/switch/semantics.md`. It defines typed, canonically ordered inputs and a fixed computation. The lower bound is a pair of admissible databases identical off one relation whose accepted outputs cannot coincide. The upper bound is a projection argument for that program. The finite checks on their own only certify the tested databases. An interpretation might be debatable in English even where a program is deterministic.

## Limits on use

All core records here are generated. Original source databases, trained weights, live services, real entity mappings and source questions from third-party evaluations are absent. The synthetic schemas draw on predictive maintenance, building energy, retail, racing, forum and event data. Background and attribution belong with the accompanying paper and release notice. This local evaluation copy grants no redistribution or upstream license. Confirm rights and attribution before any transfer.
