# Generator v3 P2 Measured-hard 50 Plan

## 1. Objective 与边界

今晚目标是验证 `P2_intent_only` 的端到端 benchmark design，并产出 exactly 50 条
pre-baseline frozen tasks。固定 cohort 在 Nanobot no-skill baseline 上必须至少
`45/50 runner-valid`，且以 runner-valid attempts 为分母的 final pass rate `<50%`。

该结果只标记为 `measured_hard_development`：不是 formal gold-valid、stable-hard 或
headline benchmark。不得把 provider/timeout/schema transport failure 当作 planning hardness，
不得根据同一轮 baseline outputs 从候选池 cherry-pick failures，也不得向 baseline prompt
注入 metric、join、temporal anchor、ranking 或 skill hints。

## 2. Frozen role separation

- Task proposer：只使用 ChatGPT subscription `gpt-5.6-sol`，
  `model_reasoning_effort=medium`。Proposer/critic/repair 只能看到 allowlisted Recruit profile，
  不能看到 real rows、gold、baseline outputs 或 human audit labels。
- Generator/oracle：Pandas + DuckDB deterministic dual execution、metamorphic checks、
  source necessity、unique winner 和 existing Generator v3 validation；LLM 不能直接 admit task。
- Baseline solver：只使用 Nanobot + DashScope `deepseek-v4-flash`，
  `enable_thinking=false`、`parallel_workers=5`、`timeout_s=600`、no-skill。
- Semantic triage：`p2_coherent_analysis_judge_v2`；source-blind judge 达标也只能
  `needs_review`。
- Final evaluator：strict output contract、semantic triage 与 independent source-grounded
  human-style factual audit 分层。只有 human `verified` 才可能 final pass。

Evaluator manifest schema 固定为 `p2_hybrid_v3`，并绑定 canonical
`p2_hybrid_evaluator_contract_v1` SHA256。contract 显式列出 deterministic output fields 与
list cardinality、semantic rubric/threshold、禁止 judge-only final pass，以及 human rubric、
factual statuses 和 final admission rule；baseline 后不得修改这些 field-level rules。

## 3. Calibration split

已完成的 4-task P2 pilot 是 calibration-only split，不进入新的 50-task cohort。Blind audit
证明 v1 的两个 pass 均为 false positives（TP=0、FP=2、TN=2、FN=0），因此 v2 policy 为：

- source-blind threshold：每维 ≥1、total ≥8、`evidence_support=2`；
- 未提供 audit label：最高状态为 `needs_review`；
- `contradicted` 或 human rubric fail：`fail`；
- `partially_verified` / `not_verifiable`：`needs_review`；
- strict + semantic + human rubric 均通过且 factual status=`verified`：`pass`。

## 4. Candidate acquisition 与 cohort freeze

Primary acquisition 在同一个 clean git commit 上使用 3 个预先固定、互不重叠的 shards；
sharding 只为降低 GPT structured-call wall time，不根据任何 proposal/result 动态路由：

- shard A：`proposal_count=20`、`proposal_slot_offset=0`；
- shard B：`proposal_count=20`、`proposal_slot_offset=20`；
- shard C：`proposal_count=20`、`proposal_slot_offset=40`；
- `episodes_per_program=2`；
- `max_repair_rounds=2`；
- `llm_timeout_seconds=300`；
- source：`/private/tmp/nanobot-benchmark-data/recruit/raw`。
- source manifest：
  `/private/tmp/nanobot-benchmark-data/recruit/official/source_manifest.json`。

三个 shards 可并行运行，但每个 shard 有独立 output directory、manifest 和 calls ledger；
合并时必须验证相同 git/implementation/profile/model/reasoning metadata。如果 accepted task 数
不足 50，只能创建 offset ≥60 的新 acquisition batch/manifest；所有补充 batch 都必须发生在
baseline freeze 之前。不得根据任何 Nanobot result 决定补充或保留哪条 task。

Live transport calibration 使用独立 excluded slot `proposal_slot=10000`。前两次在外部 call 前或
provider schema validation 阶段 fail closed；修复 explicit source-manifest binding 与 free-JSON
strict-schema transport 后，第三次确认 `gpt-5.6-sol` + medium proposal/critic 完成且
`provider_failure_programs=0`。该 slot 及其 output 不进入 candidate pool。

第一次启动 A/B/C shards 时，三个 subprocess 都误用 managed sandbox network，而不是与成功
smoke 相同的 escalated transport；每个 shard 的前 4–5 slots 全部复现
`stream disconnected before completion`，没有 accepted task。发现共同 transport cause 后立即
Ctrl-C，保留 partial directories 作为 invalid-network preflight evidence，但这些未 finalized
artifacts 不进入 candidate pool。Authoritative shards 使用新 clean commit、`_v2` directories
和 escalated network；slot ranges 与其他 frozen controls 不变。

`_v2` authoritative diagnostic 在 escalated transport 下完成 9 个 finalized slots（A=1、
B=4、C=4），另有 A slot1 完成两轮 repair 后进入 local validation；provider calls 正常，
但 accepted tasks=0。Rejection evidence 暴露两个 Harness/Generator 问题：repair prompt 只收到
粗粒度 `execution_rejected_valueerror`，丢失 missing column、invalid finite field 与
non-singleton binding 的具体 allowlisted identifiers；Pandas `FIRST_AFTER` 还会对每个 scope
重复 full sort，导致某些 invalid programs 的 context validation 长时间卡住。Diagnostic gate
触发后保留并停止 `_v2` partial shards，不进入 candidate pool。

Generator acquisition v2（run protocol `generator_v3_llm_acquisition_v2`）只做等价的
Harness improvements：repair feedback 保留 allowlisted schema/node detail；Pandas
`FIRST_AFTER` 预排序并按 group 使用 `searchsorted`，不改变 operator semantics 或 admission
threshold。对被中断的 exact repaired program 做 24-context replay，在 59.151s 内 fail closed，
明确返回 missing successor columns；旧实现数分钟停留在逐 scope sort。新的 authoritative
shards 使用 `_v3` directories、同一 0/20/40 slot ranges 与新 clean commit。

`_v3` acquisition 暴露新的 Harness robustness gap：C shard 的
slot 47 对 incompatible date representations 执行 `DIFFERENCE` 时，Pandas 抛出未捕获
`TypeError: cannot subtract DatetimeArray from ndarray[object]`，导致整个 shard exit=1。
这不是 provider failure，也不能记成 candidate rejection。A/B/D 随即 graceful stop；最终
partial ledgers 分别保留 A=7、B=8、C=7、D=5 个 finalized slots，全部作为 excluded
diagnostic，不进入 cohort。最小 fail-closed 修复让
`find_valid_episodes` 将 candidate execution 的 `TypeError` 与 `ValueError` 一样写入 rejection
ledger，同时继续让 `GoldValidationError`、`RuntimeError`、`FileNotFoundError` 与
`AssertionError` fail fast。Exact slot47 repaired program 在修复后重放 24 contexts，得到
0 accepted、24 recorded candidate rejections，不再 crash；targeted tests 22 passed，ruff
passed。由于 freezer 要求所有 source shards 使用相同 `git_sha` 与
`implementation_sha256`，不采用 mixed-version salvage；下一轮 `_v4` 必须从修复后的同一
clean commit 重新 acquisition。

`_v4` 从 post-fix clean commit `794581347bfe1a0ae0305e77241911ee863e5e41`
重新启动 A/B/C/D（offset 0/20/40/60）。40 个 finalized programs 时得到 8 accepted
programs / 16 episodes，observed yield=20%，因此在任何 baseline call 前将 supplemental
decision 冻结到
`/private/tmp/public_mtts_v3_p2_50_supplemental_prereg_v4_20260717.json`
（SHA256 `e0fe110d638c86432765615ed0bba447171c88dabbd26ad0a0e6c7f4fe665829`）。
文件预留 E–J 六个 20-slot ranges（offset 80/100/120/140/160/180）；实际先启动 E/F，
确认并发 6 无 capacity/transport failure 后启动 G/H。达到 50 episodes 后不再启动 I/J，
但所有已经启动的 shards 必须完整 finalize，不能按 accepted outcome 中途截断。

首次 A–D preflight40 暴露旧 P2 renderer 依赖 P1 exact hash registry，对 generated program
fail closed 为 `business_contract_unsupported_program`。P2 render contract 因此升级为
`intent_only_feasibility_v2`：P1 registry 不变；generic P2 objective 不读取 `rationale`、
claims、answer/checkpoint names 或 proposer-selected `required_columns`，而是由 validated
context、source-role mix 和无序 coarse semantic-family buckets 映射到 audited static phrases，
并展示每个 exposed role 的完整 trusted logical schema。materializer 计算
`p2_agent_surface_sha256`，对重复 agent surface fail closed。A–D 40-task preflight identity
`7311728bd8048181cac792dcd75632b3df2e2aac5c536f4f98963e4d5b178639`；独立目录
repeat materialization byte-identical，40/40 surfaces unique。

Pre-baseline admission 只使用 Generator evidence：source/gold parity、dual-backend validity、
metamorphic/necessity/ranking checks、P2 render leakage audit、catalog sufficiency 与 task-ID
deduplication。排除 calibration split IDs 后，按 `(program_sha256, episode_sha256, task_id)`
排序，以 program round-robin 方式选择 exactly 50；每个 program 最多 2 episodes。Selection
algorithm、input hashes、rejection ledger、selected IDs 和 output hashes 写入 immutable
cohort manifest，repeat materialization 必须 byte-identical。

首次 full-pool freeze 在任何 baseline call 前正确 fail closed：固定顺序的前 50 中有两条
`p2_agent_surface_sha256` 完全相同。`generator_v3_p2_fixed_cohort_v2` 因此把既有
duplicate-surface gate 前移到 selection admission：先对全部 candidates 做 deterministic P2
projection，在相同 program round-robin 顺序中保留首条、将后续相同 surface 标为
`rejected_duplicate_agent_surface`，再从预冻结 candidate pool 顺延补足 50。该修复不读取
Nanobot outputs，也不改变 renderer 或题面。

## 5. Baseline preregistration

在任何 solver call 前冻结：

- clean git commit、evaluator aggregate hash、P2 render/scoring contract；
- agent/gold/cohort manifest hashes；
- DashScope config SHA256 与 provider-native no-thinking preflight；
- exact 50 IDs、run ID、workspace namespace、`workers=5`、600s timeout；
- one attempt per task、no reasoning retry/replacement。

Provider/transport failure 不能算 task fail。只有在完成诊断后才允许建立独立 replacement
lineage；replacement 不能覆盖 primary ledger，且必须保持 task/model/config 不变。

## 6. Blind review 与 reporting

先产出 deterministic + semantic triage ledger，再让 blind subagents 只读取 agent-visible
task、raw result 和对应 source CSVs。至少 audit 所有 strict-valid potential pass、semantic
borderline 和随机 negative controls；若未审核全部 50，任何未审核条目只能是
`needs_review`，不得记为 pass。Audit labels 必须完整记录 task ID、五维 rubric、strict
contract、factual status、rationale 和 reproducible evidence checks，并由 evaluation manifest
绑定 exact SHA256。

最终报告至少分开统计：

- `runner_valid`、`timeout`、`retryable_provider_failure`、`runner_failure`；
- `schema_mismatch`、`semantic_coherence_failure`；
- `factual_evidence_contradicted`、`human_rubric_failure`、`needs_review`、`pass`；
- source-blind vs human confusion matrix；
- pass rate denominator、exact hashes、cost/token/time、known limitations。

若 runner-valid `<45/50`，不能判 hardness goal 达成。若 final pass rate `>=50%`，只能根据
aggregate taxonomy 改进新的 Generator/Evaluator version，并冻结一个全新 cohort；不能在当前
50 条中删掉 passes 后补 failures。

## 6.1 R1 measured diagnostic 与 R2 prereg

R1 run `generator-v3-p2-measured-hard50-r1` 已完整单跑 50/50，manifest identity
`adee3041ab1fe30aa5cc50870c090be5b2ebe3d05163fba5f6a4c23a28da0a73`。结果为
29 runner-valid、21 timeout；所有 timeout 均为 observable `agent_tool_loop`，checkpoint
42–124+、provider transient errors=0，因此 R1 是 runner-validity `NO-GO`，即使 final pass
很低也不能称为 hardness success。

Frozen `p2_hybrid_v3` 对 R1 得到 21 timeout、20 `schema_mismatch`、8
`semantic_coherence_failure`、1 `needs_review`。20 个 schema failures 全部来自同一 Harness
extraction bug：Nanobot session 在 `Final Answer:` 后返回完整 fenced JSON 时，旧 parser 删除
opening backticks 却保留 `json\n`。Independent blind audit 覆盖 50/50：strict 9 pass / 41 fail，human
rubric 25 pass / 25 fail，factual statuses 为 17 verified / 9 partially_verified / 3 contradicted /
21 not_verifiable。Human-audited final 为 49 fail、1 needs_review、0 pass；两次 single-judge
triage verdict 仅 7/9 一致（77.8%），低于 90% calibration gate。

R2 必须作为全新 lineage/systematic version，不能覆盖 R1：

- Runner 只 unwrap `Final answer:` 后恰好一个完整 JSON fence；不修复任意 prose/invalid JSON。
- P2 render contract 升级为 `intent_only_feasibility_v3_bounded_execution`，对所有题统一加入
  480s / 60 tool-call stop contract，不披露 metric、join、temporal anchor、ranking 或 plan。
- Evaluator contract 升级为 `p2_hybrid_evaluator_contract_v2`：每条 strict-valid answer 做 3
  次 source-blind judgments，以 per-dimension median 再 threshold；human verified gate 不变。
- 先对以下 5 个 R1 timeout IDs 做 R2 smoke，随后无论 smoke outcome 如何都从 final R2 cohort
  排除，避免同题重复 attempt：
  `public_mtts:v3exp:02e1d5ab6143fb27573ddd60`、
  `public_mtts:v3exp:0b2e56ed9b5cbbee02e9ee59`、
  `public_mtts:v3exp:2dbdea2f6a63c4fe2c96e02a`、
  `public_mtts:v3exp:34ab7a8a8de450601941878b`、
  `public_mtts:v3exp:365aeb71f4078fbf348c595e`。
- Smoke 使用同一 DashScope no-thinking config、workers=5、timeout=600；至少 4/5 runner-valid
  才允许冻结新的 exactly-50 R2 cohort。

R2 完整 50 attempts 后判定 provider-invalid：5 `ok`、6 `timeout`、39 `llm_error`。39/39
`llm_error` 都是重试 4 次仍失败的 `Connection error`，其中 35 条发生在 initial request，
集中于 2026-07-17 09:19:42--09:33:53；这些不能计入 task hardness 或 pass-rate denominator。
独立 health probe 于 10:10:29 返回 `HEALTH_OK` 且 `reasoning_deltas=0`，但不会追认 R2 有效。

R3 使用独立 calibration-only split 校准 Nanobot 原生 `maxToolIterations=35`。该设置命中上限时
由 runtime 在同一 attempt 内执行 no-tools finalization，避免默认 200 iterations 在 600s wall
timeout 前无法收束。Calibration tasks 无论结果如何均从 R3 final cohort 排除；只有 calibration
runner-valid gate 通过并再次确认 provider health，才冻结新的 exactly-50 lineage。R3 不修改 P2
question、input views、evaluator contract 或 hidden artifacts。

## 6.2 R3 final outcome

Calibration-only split 在同一 DashScope no-thinking runtime 上得到 `10/10 runner-valid`，随后冻结
R3 cohort：50 tasks、29 programs、50 unique agent surfaces，10 个 calibration IDs 全部排除，
2 个 duplicate surfaces 在 pre-baseline admission 中 fail closed。独立 repeat materialization 的
14 个 artifacts byte-identical；cohort identity 为
`4e09703a6ceaa4ff770c5441e02ceedd81a3d246d3fb7eb23aa12f39b5ca40a9`。

R3 exactly-once baseline raw ledger 为 44 `ok` / 6 `failed`。Fatal-only deterministic
reclassification 只修正 2 条已有完整 final answer 的 recovered-transient false fatal，不重跑任务；
normalized ledger 为 `46/50 runner-valid`、1 unrecovered `llm_error`、3
`missing_final_answer`、0 timeout。38 条 runner-valid answers 通过 strict JSON contract，8 条
为 `schema_mismatch`。

50/50 blind source-grounded audits 完成后，第二轮 frozen evaluator 得到 `8 pass`、3
`needs_review`、39 `fail`，即 all-task pass rate 16.0%、runner-valid pass rate 17.39%。两轮使用
相同 human labels 的 exact final-status agreement 为 90.0%，pass/non-pass agreement 92.0%，达到
预注册 90% calibration gate；source-blind triage agreement 为 86.84%，因此 semantic judge 仍不能
独立产生 final pass。

本实验 acceptance criteria 全部满足，结论为 `measured_hard_development` GO，不升级为 formal
gold-valid、stable-hard 或 headline。完整报告见
`docs/superpowers/specs/2026-07-17-generator-v3-p2-measured-hard-50-report.md`。

## 7. Acceptance criteria

1. GPT proposer metadata 确认 `gpt-5.6-sol` + medium，且 accepted tasks 全部通过 deterministic
   Generator v3 gates。
2. Exactly 50 non-calibration P2 tasks，cohort selection 与 repeat hashes 可复现。
3. Baseline manifest 绑定 task/scorer/config/code，Nanobot runtime 确认 DashScope no-thinking、
   workers=5、timeout=600。
4. 至少 45 runner-valid，所有 non-runner failures 单独分类。
5. Independent blind factual review 可复现，potential pass 不由 same-model judge 独立决定。
6. Final pass rate `<50%`，结果诚实标记为 `measured_hard_development`。
7. Relevant tests、ruff、`git diff --check` 全部通过，README/report/artifact lineage 完整。
