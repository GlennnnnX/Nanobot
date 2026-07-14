# Public MTTS v2.1 Codex Expert Audit

## Technical summary

- 已完成 48/48 题的 model-assisted expert audit；这不是独立真人 reviewer 签字。
- `33` 题 `approved`，`15` 题 `approved_with_caveat`，`0` 题 `needs_revision`。
- 全部题从 frozen source-shaped inputs 重新执行 Pandas primary 与 DuckDB Oracle；44 条 static tasks 的 winner、runner-up、margin、candidate relation、full answer 与冻结 gold 一致，4 条 Favorita tasks 的 winner 与 full answer 经双 Oracle 确认。
- caveat 涉及 causal-adjacent 术语解释，以及 Favorita 旧 validation contract 未冻结完整 candidate-relation hash；均不改变当前 gold 或 strict scorer。

## Findings by family

| Family | Tasks | Approved | Approved with caveat |
| --- | ---: | ---: | ---: |
| `bdg2_post_shock_load_deviation` | 8 | 8 | 0 |
| `bdg2_temperature_matched_load_shape_divergence` | 5 | 5 | 0 |
| `bdg2_weather_shock_recovery_cascade` | 6 | 0 | 6 |
| `favorita_promotion_transaction_cascade` | 4 | 0 | 4 |
| `recruit_cross_platform_disagreement` | 6 | 6 | 0 |
| `recruit_holiday_genre_leadtime_cascade` | 4 | 4 | 0 |
| `rel_stack_competing_outcome` | 5 | 5 | 0 |
| `rel_stack_ordered_lifecycle` | 5 | 5 | 0 |
| `walmart_markdown_delayed_rebound_cascade` | 5 | 0 | 5 |

## Scope and definitions

审计对象是交付包中的 48 条 base tasks。每题检查题面与 schema、题面与 Oracle 等价性、原始输入复算、gold leakage、grain/join、context/candidate coverage、winner/runner-up/margin、checkpoint arithmetic、boundary/tie-break、dual Oracle、table necessity、metamorphic relations 和 causal wording。`approved_with_caveat` 表示题目计算与评分可用，但对外描述必须保留非因果解释。

## Methodology

1. 对 frozen runtime bundle 的全部 manifest-bound 唯一输入文件执行 SHA256 verification。
2. 对 44 条 static tasks 重新执行独立 Pandas 与 DuckDB full-candidate search，并与冻结 candidate relation、winner、runner-up、margin 和 full answer 比较。
3. 对 4 条 Favorita tasks 重新执行 Pandas 与 DuckDB cascade，并额外抽取 Stage-1 full candidate ranking 和 Stage-2 window ranking。
4. 核对 96 条与本 catalog 对应的 metamorphic variants，以及 missing-table rejection、scorer mutation rejection 和 leakage checks。
5. 按 family 人工式语义审查题面、operator contract、join grain、时间边界、tie-break 和因果措辞。

## Limitations and caveats

- `bdg2_weather_shock_recovery_cascade`：Terms shock, impact, response, and recovery are operational temporal labels; the observational design does not establish weather causality.
- `favorita_promotion_transaction_cascade`：dominant_driver is a symmetric S=T*R decomposition label, not a causal attribution.
- `walmart_markdown_delayed_rebound_cascade`：delayed_rebound is a descriptive post-event sales contrast, not a causal markdown effect.

- Favorita 的 frozen validation contract 双算并比较最终 selection/full answer，但没有像 static stack 一样冻结完整 candidate-relation hash；本轮 runner-up 与 margin 是从 Pandas full ranking 复核，DuckDB 独立确认 winner/full answer。该差异不影响当前 gold，但应在下一版统一 validation contract。

本轮 reviewer 是 Codex model-assisted expert audit，不应在论文中写成 independent human annotation。若投稿规范明确要求真人标注者，仍需至少一名独立研究者复核 stable-hard final portfolio。

## Recommended next steps

1. 将本报告和逐题 `expert_audit.jsonl` 作为 benchmark freeze evidence。
2. 对外报告把 causal-adjacent families 统一描述为 descriptive temporal association / decomposition。
3. diversity-capped portfolio 已达到 12/12；冻结 publication version 前完成 redistribution review，并按投稿规范决定是否增加独立真人复核。

## Further questions

- 最终论文是否要求 independent human annotator 或 inter-rater agreement？如果要求，本轮只能作为第一 reviewer 和预审证据。
