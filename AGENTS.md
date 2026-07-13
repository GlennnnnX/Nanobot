# AGENTS.md

## Hybrid Benchmark Boundary

本项目当前目标是搭建一套可复现的 benchmark framework，用来暴露现有 agentic framework 的不足，再用 skill / profile / prompt intervention 做对照优化。

保持 baseline harness 和 agent improvement 分层：

- Baseline harness 可以做：dataset ingest、canonical schema、runner bookkeeping、output contract、failure classification、deterministic evaluator plumbing、result summary、运行环境说明。
- Baseline harness 不应做：给特定 source 注入解题步骤、隐藏领域知识、自动修正答案、为提高分数改写 task question，或把 skill 逻辑混入 baseline prompt。
- Skill / prompt / framework 优化必须进入单独的 intervention profile、run id 或实验分支，并与固定 baseline 对照。
- 如果一个改动只是让 benchmark 稳定、公平、可统计地运行，它属于 harness；如果一个改动教 agent 怎么更好解题，它属于 intervention，不能污染 baseline。

## Benchmark Concurrency

- 独立 task 的 baseline、repeat 和 skill comparison 默认使用 `--parallel-workers 5`；每题仍必须使用独立 workspace directory 和 session。
- 不要在同一个已启动的 run 中途修改并发。需要改变 worker 数时，新建 run id、manifest、results 和 workspace namespace。
- 只有出现可复现的 provider/API capacity、quota 或 transport 异常时才降低并发，并在 experiment report 中记录原并发、调整后并发和原因。不能把降并发后的 replacement 偷换成原 run 的有效结果。

写 spec 文档时默认使用 mixed Chinese-English：业务背景、用户场景、产品逻辑、acceptance criteria 用中文；technical terms、API names、field names、state names、function names、error codes 保持英文。

## Documentation Maintenance

以后修改用户可见脚本、命令、report、workflow、目录结构或协作流程时，顺手更新 `README.md` 的对应说明。

`README.md` 主语言用中文；technical identifiers、CLI flags、API names、field names、status labels、taxonomy tags 和 error codes 保持英文。
