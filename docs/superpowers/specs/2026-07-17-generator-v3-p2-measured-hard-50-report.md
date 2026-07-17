# Generator v3 P2 Measured-hard 50 Report

## 1. 结论

`P2_intent_only` 的本轮 end-to-end design 已跑通。最终固定 cohort 为 exactly 50 tasks，
Nanobot + DashScope `deepseek-v4-flash` no-skill baseline 在 `workers=5`、`timeout_s=600`、
`maxToolIterations=35` 下得到 `46/50 runner-valid`。冻结的 Hybrid Evaluator 加 blind
source-grounded audit 后为：

- `8 pass`、`3 needs_review`、`39 fail`；
- all-task pass rate `8/50 = 16.0%`；
- runner-valid pass rate `8/46 = 17.39%`；
- repeat-calibration exact final-status agreement `45/50 = 90.0%`，pass/non-pass agreement
  `46/50 = 92.0%`，预注册 calibration gate 为 `pass`。

因此本轮结论是 **GO for `measured_hard_development`**。它证明 P2 可以形成 runner-valid、
低 baseline pass-rate 的 autonomous-analysis development set；它不是 formal gold-valid、
stable-hard 或 headline benchmark，不能据此作这些更强声明。

## 2. Frozen design 与 lineage

Task acquisition 使用 ChatGPT subscription `gpt-5.6-sol`、
`model_reasoning_effort=medium`。A--H 八个 authoritative shards 共完成 160 proposal slots，
得到 31 个 `l1_provisional_verified_programs` / 62 episodes，provider failures 为 0。全部 shards
共享 generation commit `794581347bfe1a0ae0305e77241911ee863e5e41`；Generator admission
仍由 deterministic Pandas + DuckDB execution、metamorphic/source-necessity/ranking checks 决定，
LLM 不能直接 admit task。

R3 cohort 在任何 baseline call 前从 acquisition pool 冻结：29 programs、50 tasks、50 unique
`p2_agent_surface_sha256`，排除 10 calibration tasks，并 fail-closed 跳过 2 duplicate surfaces。
selection policy 为
`program_sha256_round_robin_then_episode_sha256_skip_duplicate_p2_agent_surface_v2`；独立 repeat
materialization 的 14 个 artifact files byte-identical。

关键 lineage：

- cohort identity: `4e09703a6ceaa4ff770c5441e02ceedd81a3d246d3fb7eb23aa12f39b5ca40a9`；
- cohort manifest SHA256: `091e789f6eb695770446cb4e6aa22781903f3a7aa6d146ed950b66e8f4709f46`；
- P2 intent manifest SHA256: `5848456f1eb560d658c838016641a20d8eb4d06591a1fdca93566a23bd22b12b`；
- calibration split: `10/10 runner-valid`，manifest identity
  `407e8b49817736bda01c48d84621be7c53b48902b2e127b38a75757cbd1073b8`；
- R3 baseline manifest identity:
  `42755a71cf43ce538a401c59ddc34f7cb1ecfbf51037d953e7ef97f0df30ef4d`；
- R3 baseline commit: `5aef875ad884fd049b8d8c0e021b8a629ef02a17`，clean worktree。

R1 是 29 runner-valid / 21 observable `agent_tool_loop` timeouts 的 runner-validity NO-GO；R2
因 39 unrecovered provider `Connection error` 判为 provider-invalid。R3 是新的 independent lineage，
没有覆盖或挑选 R1/R2 results。

## 3. Baseline runtime 与 failure classification

R3 使用入库 config `nanobot_probe/configs/dashscope_no_thinking_p2_max35.json`，manifest 实际绑定：

- `provider=dashscope`、`model=deepseek-v4-flash`；
- `reasoningEffort=none`，provider-native `enable_thinking=false`；
- `parallel_workers=5`、`timeout_s=600`、`retries=0`；
- exactly one attempt per task，no-skill；
- `maxToolIterations=35`，达到上限时在同一 attempt 内 no-tools finalization。

Raw ledger 为 44 `ok` / 6 `failed`。其中 2 条已经产生完整 final JSON，只因 stderr 保留了已恢复的
transient warning 而被旧 runner 错标；deterministic fatal-only classifier 没有重跑 task，而是生成
独立 normalized ledger。Normalized 结果为：

| Outcome | Count | Interpretation |
|---|---:|---|
| `runner-valid` | 46 | 有 non-empty final answer，可进入 deterministic contract check |
| `llm_error` | 1 | unrecovered incomplete chunked response，无 final answer |
| `missing_final_answer` | 3 | runner 结束但没有 final answer |
| `timeout` | 0 | 无 wall timeout |

Normalized 46 条中 38 条通过 strict JSON field/cardinality contract，8 条为 `schema_mismatch`。
Raw results SHA256 为 `0b331d02519fb718d5963f7e85bd02b9ca2a7ec2e107c387066baf770e0a41be`；
normalized results SHA256 为
`d454867c07e062bc814c9fb344b21039c448aa67c60d2c5604b277517763c4dd`；
reclassification manifest SHA256 为
`b8d3e1dc745200154bd8da1ec91d82a678789daa8caae99a6c28fca8f2fe86e0`。

50 attempts 累计 task duration 为 16,269.867s，median 307.677s、p95 540.105s、max 546.888s；
并发日志覆盖 2026-07-17 10:29:58--11:27:00。Solver token usage 与 dollar cost 未由 baseline
harness 可靠记录，报告为 `not_instrumented` / `not_recorded`，不做事后估算。

## 4. Evaluator、blind audit 与 calibration

Evaluator 在 baseline 前冻结为 `p2_hybrid_v4` +
`p2_hybrid_evaluator_contract_v2`，contract SHA256
`1edaef783b11d627dca4ce29e8fac29cd0ca8748bbac9b149f6b92d62de1a796`。
每条 strict-valid answer 做 3 次 source-blind judge，按 per-dimension median 聚合；semantic judge
单独不能 final pass。

第一轮 source-blind ledger 在 38 条 strict-valid answers 上执行 114 judge calls，得到 10
`needs_review` 与 28 `semantic_coherence_failure`；加上 8 schema failures、1 `llm_error`、3
`missing_final_answer` 后，没有直接 pass。相对 blind audit 的 strict-valid confusion matrix 为：

| First triage | Human positive | Human non-positive |
|---|---:|---:|
| positive | TP=6 | FP=4 |
| negative | FN=7 | TN=21 |

Blind human-style audit 由三个 independent GPT-5.6-sol medium subagents 分片完成 17/17/16 条。
每个 auditor 只获得 agent-visible task、raw answer 和对应 source CSV，禁止读取 hidden gold、program、
evaluator scores、thread memory；merged 50 labels 与 deterministic strict contract 零冲突。Audit aggregate：

- strict contract: 38 pass / 12 fail；
- human rubric: 32 pass / 18 fail；
- factual evidence: 13 verified / 20 partially_verified / 13 contradicted / 4 not_verifiable。

第二轮使用同一 frozen evaluator contract、同一 3-replicate policy，并绑定 exact human-label hash。
Final outcome taxonomy：

| Final outcome / failure type | Count |
|---|---:|
| `pass` | 8 |
| `needs_review` / `factual_evidence_not_verified` | 3 |
| `semantic_coherence_failure` | 27 |
| `schema_mismatch` | 8 |
| `llm_error` | 1 |
| `missing_final_answer` | 3 |

第二轮 strict-valid confusion matrix 改善为 TP=8、FP=3、FN=5、TN=22。两轮 final decision 的
exact status agreement 为 90.0%，pass/non-pass agreement 为 92.0%，达到冻结的 90% gate。
Automated triage agreement 只有 `33/38 = 86.84%`，这是已知 limitation；因此本设计仍要求
source-grounded human gate，不能把 semantic judge 升格为独立 final evaluator。

Final scores SHA256 为
`cce243fcf6b019029e47d697ebce23ff905d00f31690587c74c23e47d14e0d5b`，evaluation manifest
identity 为 `1c3864f35b37e0e65ffd8cc5c716a1d30632619550311b4c4654eb29607732be`。
Repeat-calibration identity 为
`ce711b051780b2aad983b6c012b720b9ba731b9421c78b477982f8c7e0ae3355`。

两轮 evaluator 分别使用 313,327 与 314,723 total tokens，累计 judge duration 分别为
1,439.861s 与 1,450.749s；API dollar cost 未记录。Acquisition 的 631 recorded calls / 634 API
attempts 累计 15,287,900 input tokens、2,761,395 output tokens，其中 1,027,703 为 reasoning
output tokens；这些是 proposer/critic/repair 成本，不是 Nanobot baseline solver token usage。

## 5. Acceptance audit

| Criterion | Result | Evidence |
|---|---|---|
| GPT proposer 为 `gpt-5.6-sol` medium | PASS | 8 shards、160 slots、provider failures=0 |
| exactly 50 且 repeat materialization 一致 | PASS | 50 tasks / 29 programs / 50 unique surfaces |
| manifest-bound no-thinking baseline | PASS | DashScope、workers=5、600s、max35、one attempt |
| runner-valid ≥45 | PASS | 46/50 |
| blind factual review 完整 | PASS | 50/50 audited，labels hash-bound |
| final pass rate <50% | PASS | 8/46 = 17.39% runner-valid denominator |
| reproducibility checks | PASS | relevant pytest、ruff、`git diff --check` 均通过 |

Machine-readable evidence 位于：

- `reports/generator_v3_p2_measured_hard50_r3_summary.json`；
- `reports/generator_v3_p2_measured_hard50_r3_blind_audit_labels.jsonl`；
- `reports/generator_v3_p2_measured_hard50_r3_evaluator_repeat_calibration.jsonl`。

## 6. Limitations 与 next gate

本轮每题只跑一次、只测一个 baseline model。Blind review 是 independent simulated human review，
不是现实 reviewer panel；两轮 evaluator pass count 从 6 变为 8，且 automated triage agreement
未达到 90%。Source pool 仍是 engineering pool，不具备 formal stable-hard admission。

下一阶段若要升级 claim，应冻结新的 protocol，进行真实 reviewer adjudication、multi-run stability、
跨 model baseline 与 scorer repeatability；不能回头从本 50-task cohort 删除 8 个 passes 或用同轮
outputs 改题。本轮最重要的设计结论是：P2 可以继续，但 final evaluator 必须保持
deterministic contract + replicated semantic triage + source-grounded audit 三层分离。
