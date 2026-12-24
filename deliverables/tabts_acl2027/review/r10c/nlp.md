# 独立匿名审稿报告：NLP 科学贡献、语言理解测量与相关工作

## 总体判断

本文提出 TAB TS，核心问题是：在给定 English report、schema、constraints、analysis guide 和 data-coverage contract 时，哪些 whole relations 足以保证得到被 grader 接受的答案。作者把 “need a table” 定义为对所有 admissible databases 的 sufficiency，并为每个纳入关系构造只改变该关系、且 accepted answer sets 不相交的 witness；再用 projection argument 说明保留下来的关系足以计算固定 interpreter 的输出。此后，论文把 coverage guarantee、日期位置、当前 measurement 以及 paragraph order 作为 controlled contrasts，测试 table selection 和 document reading。

这是一个有实质新意、且比“reference SQL 中出现了哪些表”更精确的 retrieval target。尤其是把 inclusion certificate、exclusion/sufficiency argument 和 coverage policy 分开，能揭露 SQL-derived labels 与真实可答性之间的差别。补充材料的可复现性也不错：我在隔离的 `/private/tmp` 目录解压两份 ZIP，运行 `check_release.py` 和 `evaluator/check.py`，二者都通过；自带检查确认了 400 core requests、133 policy requests、1,010 个 certified memberships，以及 106 个 changing / 27 个 invariant policy cases。因此，本文的主要数字没有发现已证实的算术错误。

但就 ACL 的 NLP 论文标准而言，我的结论是 **Weak Reject（2/5，信心 0.78）**。原因不是 formal definition 或 artifact 不严谨，而是论文把一个主要由作者固定 interpreter、重复模板和 synthetic schema 定义的 database-sufficiency benchmark，解释成了较广义的 English language-understanding measurement；现有实验不足以支撑这个外推。若作为 database/query semantics 的 benchmark，本文很有潜力；若作为 ACL 的 NLP benchmark，需补上独立的人类语义验证、更独立且更自然的任务、与最接近 retrieval baselines 的同条件比较，以及对 model failure 的更严格归因。

## 1. 论文实际贡献是什么

### 1.1 核心贡献（有证据支持）

最有价值的贡献是一个明确的 evaluation target：表的必要性不是“SQL 是否引用了该表”，而是“在公开 contract 所允许的所有 database 上，仅凭这些 relations 是否存在一个函数可以返回 accepted answer”。对于 proposed set `K`，每个 `t in K` 的 two-database witness 可以排除任何不读取 `t` 的 solver；对 `K` 的 sufficiency argument 则说明输出只依赖 `D|K`。这比 table-F1 against reference SQL 更接近 retrieval 后续真正要做的事情。

第二个贡献是 policy contrast。论文在 racing/retail 的 133 个 requests 上保持 question 和 SQL 不变，只交换“哪一个 directory 可以 incomplete”的 guarantee；作者报告 106 个 least sets 改变、27 个不变，并给出 Equation (1) 的 membership correction。这是一个可解释的反例：join 在 complete coverage 下可以是冗余的，在 weaker coverage 下却是必要的。

第三个贡献是把 table selection 与 document interpretation 拆成两个 endpoint。整包 Qwen/Phi 选择几乎不通过 changing four-way assignments，而给定正确 core set 后再单独读 directory policy 的表现明显更高。这说明“schema/table retrieval”和“规则读取/路由”不能由一个 SQL-derived overlap score 代替。

### 1.2 与最接近工作的关系

本文与已有工作的差别是清楚且有价值的，但相关工作论证仍不够深。

* TARGET 将 table retrieval 放在 generative task pipeline 中，主要问 retriever 是否把与 query 相关的表排在前面，并在不同数据集、任务和 context 中观察 retrieval 对生成的影响（[TARGET](https://arxiv.org/abs/2505.11545)）。TAB TS 问的是更强的 semantic property：表是否在所有 admissible inputs 上都可被删掉而仍保留一个可接受答案。因此二者的 ground truth 不是同一个对象，不能把 TAB TS 的 F1 直接当作 TARGET 的改进或替代。
* REaR、CORE-T、JoinGR 和其他 schema-retrieval 方法主要建模 joinability、compatible tables 或 graph traversal；BEAVER 关注 real enterprise text-to-SQL 的执行正确性（[REaR](https://aclanthology.org/2026.acl-long.1826/)、[CORE-T](https://aclanthology.org/2026.emnlp-main.89/)、[BEAVER](https://arxiv.org/abs/2409.02038)）。TAB TS 的最小 sufficient set 是一个新的 label semantics，但论文没有在同一个公开输入上把这些 baseline 重跑，因而无法说明其困难来自 semantic necessity 还是 schema/table retrieval 本身。
* MultiTabQA 的目标是从多表中生成答案表，包含多表关联和输出结构；TempTabQA 关注 semi-structured tables 上的 temporal reasoning（[MultiTabQA](https://aclanthology.org/2023.acl-long.348/)、[TempTabQA](https://aclanthology.org/2023.emnlp-main.149/)）。它们不是直接竞争者，但说明现有 table QA 往往把“哪些表可见”与“答案如何生成”一起评估。本文选择在 answer computation 之前单独评估 table selection，是合理的新 framing；需要更明确地解释这不是在取代 answer QA，而是在定义一个 retrieval-side diagnostic。
* 本文引用的 contrast-set 和 ambiguity work 能支持 controlled intervention 的方法论，但 TAB TS 的请求大部分是作者重写/构造的 analytical reports。它不像 MultiTabQA、TempTabQA 或 BEAVER 那样提供大量自然问题、真实用户分布或独立 annotator consensus，故 language understanding 的 claim 不能直接与这些 benchmark 的 human-grounded claim 对齐。

## 2. NLP 科学贡献的主要问题

### 2.1 标准 91.0% 主要测到 target/template 重复，不是新组合的语义理解

论文自己给出的结果已经显示这一点。v5.0 的 lexical selector 在 least-set target 上为 91.0% exact；但六个 schema 中只有 24 个 distinct targets，且在熟悉 target 的请求上 330/353 正确，在其余 47 个 target-unseen 请求上为 0。每个 distinct target 单独 hold out 时，16 个 folds 只有 49/178（38.1%）正确（Section 4.1，PDF p.5；`rresults.tex`）。这不是 arithmetic error，而是对 headline score 的重要解释：普通 split 让 selector 可以从 schema、recurrent wording 和已有 target 组合中回忆表集合。

作者把这些结果作为“高 overlap score overstates success on new combinations”的警示，这一结论是可信的；但是论文没有把 target-unseen split 作为主 benchmark protocol，也没有给出一个独立、预注册的 compositional split 作为主要排行榜。当前表格先给出 91.0% 这样的高数字，再在后文解释它受 repetition 影响，读者容易把两种能力混在一起。至少应把结果拆成：seen target、unseen target with seen decisions、unseen schema、unseen operation，以及 human upper bound；并报告每一类的 macro confidence interval。

更根本的是，`question` 不是自由的自然语言任务。六个 schema、30 个 operations、重复 formulas、shared guide 和 schema-specific names 同时提供了强 lexical shortcuts。作者在 `rbank.tex` 的 Scope and versions（PDF p.2）和 `rbuild.tex` 中明确承认 operations/phrases recur、400 requests 全部 constructed、且没有 independent human judgments of naturalness。这些限制足以让本文成为很好的 *controlled diagnostic*，却不足以称为一般的 language-understanding benchmark。

### 2.2 policy contrast 证明的是 in-context routing failure，不足以证明一般语言理解失败

policy task 的 design 是本文最有说服力的 NLP-style contrast，但范围很窄：133 个 requests、两个 schemas、200 个 distinct policy texts（192 个 dated variants），文档使用两个 named profiles 和小 grammar。整包 Qwen/Phi 在 changing pair/four-way assignment 上几乎完全失败；把 core selection 和 policy reading 拆开、并把正确 core set 直接交给 controller 后，结果显著改善。Qwen 对 paragraph reorder 的 response（Text A 282/384 changed，active policy 68/384；Text B 248/384 vs. 58/384）也显示输入顺序偏差。

这些结果支持一个较窄且有用的命题：在该 packet format 下，模型的 rule extraction、profile routing 和 set composition 不是一个可靠的单步操作。但是它们不能单独支持“模型不理解 English coverage guarantees”的广泛结论，原因有三：

1. 共同 analysis guide 很长且高度模板化，输入还包含完整 key maps；模型的失败可能是 context allocation、JSON protocol、position/name heuristic 或 composition，而不是对 sentence meaning 的不理解。
2. 论文只测试 Qwen3-4B 与 Phi-4-mini 的 quantized、single-turn、greedy local runs。小模型和固定 prompt 对该结果的适用范围很有限；没有较强 instruction model、专用 parser、human baseline 或 calibrated prompted baseline。
3. 论文确实用 parser/controlled component 做了定位，这一点是优点；但“给定 true core set，document reader + controller 通过”本身改变了任务接口，不能作为 end-to-end language-understanding upper bound。

建议作者把 claim 改成“a controlled diagnosis of policy-routing and compositional retrieval under explicit contracts”，并加入 human annotators 对同一 packet 的 independently written table set、ambiguity judgment 和 rationale。若人类也在 400 个 constructed reports 上有显著 disagreement，则应把 labels 描述为 fixed-program interpretation labels，而不是语言真值。

### 2.3 AI reviewer agreement 不是语言有效性验证

两组 AI reviewers 对 398/397 个 core sets 匹配、agree on 395，看起来很高；但在删除一个 sentence 后仍有多个合理 targets 的 43 controls 上，双方只在 16 个 cases flag ambiguity，且所有把 incomplete racing requests 判为 clear 的 28 个 readings 都含有 glossary 中提到的 table。附录明确写出这些是 same-family AI sessions，不能作为 independent human judgments。

这个对照实际说明：reviewer agreement 可能由共同 glossary/template 和相同 model priors 产生，不能验证“English request 唯一确定了作者想表达的 operation”。论文应该把该结果放到 validity threat 中，而不是让高 agreement 在正文中承担 label reliability 的暗示。最低修正是：由至少两名独立 human annotators（不知道 gold/program）给出 target、ambiguity 和可接受 alternative；报告 agreement，并把有争议的 requests 单列或从主 leaderboard 排除。

## 3. 任务定义与 evidence 的严谨性

### 3.1 formal label 本身成立，但它是 interpretation-relative、contract-relative 的规范性定义

作者对 `least set` 的定义和 witness 逻辑是合理的。`K` 的每个 membership 都有只改变该 relation 的 separating pair；`K` 的 sufficiency 由固定 Python reader 的 consumed columns、grouping、membership、return fields 推导。作者还用 DuckDB/Python、两种 row order、pooled products 和 tolerance stress test 复核；这些是明显强项。

但 `K` 不是 English question 的唯一客观答案，而是“given the published interpretation, contract and accepted-output interface”下的答案。作者在 Limitations（PDF p.8–9）也承认 certificate 可以 certify a mistaken interpretation，且两个 implementation 可能共享同一个 assumption。这个 caveat 应该升级为 central distinction：本文测量的是 *semantic sufficiency under a formalized interpreter*，不是 unrestricted user intent 或 general language semantics。

此外，whole-relation access、exact answer、empty list/Null policy、floating tolerance 和 placeholder parent adapter 都是很强的 interface choices。真实 retrieval 可能按 column、partition、cache、metadata 或 approximate answer 收费；表级 exactness 会惩罚一个不会影响答案的 extra table。这可以是合理的 benchmark target，但不能把 least set 直接解释成 universally optimal retrieval。

### 3.2 witness 证据有强逻辑意义，但有限测试不能替代完整 independent oracle

论文正确指出“failed search cannot establish irrelevance”，并为每个 included table 提供 witness；这比随机 perturbation 强很多。然而 sufficiency 一端仍主要依赖作者检查 canonical Python computation，并由 SQL 与 Python 共享 specifications、input construction 和 evaluation（`rbuild.tex`，Appendix B，PDF p.13）。补充包的 `cards.jsonl`、controller 和 checker 通过了作者提供的 consistency tests，但这不能证明 400 个 natural-language parses 与 intended reports 一致，也不能证明外部 evaluator 的所有 admissible inputs 都被独立实现覆盖。

本文不需要再声称 finite checks 证明了 universal sufficiency；恰当的表述应是“certificates for the published interpreter, with independently replayable finite evidence”。若要强化 claim，应提供一个真正独立的 oracle（例如独立实现的 parser/reader 或 theorem-checkable dependency specification），并将 human interpretation disagreement 与 program sufficiency 分成两个 annotation layers。

### 3.3 外部 Spider/BIRD 检查是有启发的 stress test，不是外部验证集

Section 5 展示了 BIRD university country-code swap、BIRD loan/account coverage change、Spider restricted-fragment checks，以及 transfer selector。它们很好地说明 reference SQL 可能有 redundant join 或 missing semantic filter；例如 717,146 个 university-country swaps 中 5,844 个改变 restricted answer 而没有改变 reference answer。

但这些结果是 selective reconstruction，不是对自然语言任务的 independent evaluation：

* 只保留满足 flat inner equijoin、unique parent、stable answer、restricted fragment 等条件的程序；最后只报告少量 cases（BIRD strict cases 5 个，另有 7 个 calendar-sensitive candidates；Spider 202 programs/229 pairs）。
* data archive 明确说没有随包提供原始 source questions、SQL 或 databases，需要 reviewer 自行取得第三方 release；因此本审稿环境无法从两份补充 ZIP 独立重跑其 BIRD/Spider numbers，只能核对 derived indicators 和脚本。
* BIRD/Spider 的 reference SQL、evidence 和 question 可能本身不一致，论文也引用 annotation-error work 承认这一点。因而该 section 支持“reference labels are not universally sufficient”的 claim，但不能支持 TAB TS labels 已经具有现实用户语义有效性。

建议把 Section 5 明确命名为 `external stress tests`，不要把它当作 external validity；最好提供可公开重建的 question/SQL/database hashes、运行脚本、筛选前后的完整 item list，以及在未看 intervention 的 held-out subset 上的结果。

## 4. 相关工作中的具体缺口

本文列举 TARGET、REaR、CORE-T、JoinGR、BEAVER、MultiTabQA、TempTabQA 等工作，但大多只有一两句定位，没有回答以下关键问题：

1. 在 TARGET 的 table-retrieval setting 中，若把 ground truth 改为 TAB TS least set，现有 BM25/dense retrievers 的排名和 downstream answer accuracy 是否变化？
2. REaR/CORE-T/JoinGR 的训练目标是 joinability 或 coherent retrieval；它们是否能利用 coverage contract？如果不能，给一个 counterexample；如果能，TAB TS 的新任务究竟增加哪一个不可由已有 labels 表达的 dimension？
3. MultiTabQA/TempTabQA 评估 answer generation/temporal reasoning；TAB TS 的 answer task 仅用于 mask/adapter 检验。作者应明确 benchmark 的 primary endpoint 是 pre-execution relation selection，而不是另一个 table QA dataset。
4. 论文以 table-F1 的 failure 作为动机，但没有给出与现代 table retriever 的 apples-to-apples leaderboard。当前只比较 TF–IDF、BGE、E5、BM25/MiniLM、一个 transfer ridge 和两个小 local models。这个阵容足以做 diagnosis，不足以支持对 field performance 的结论。

相关工作章节应新增一个 comparison table，列出每项工作的 input (question/schema/rows/docs)、target label、access budget、whether labels are execution-independent、是否有 human grounding、以及 TAB TS 的差异；再至少在相同 schema packet 上复现两个公开 retrieval baseline。否则读者很难判断本文是新 task、已有 task 的新 label，还是一个特殊的 adversarial test suite。

## 5. 具体且可执行的修改建议（按优先级）

### 必须修改

1. **收窄主张。** 标题、abstract 和 conclusion 明确写成“formal table sufficiency / coverage-policy diagnosis under a fixed interpreter”，不要暗示 91%/0% 是一般 English language understanding 的估计。
2. **把独立组合泛化作为主评测。** 预先定义 target-unseen、schema-unseen、operation-unseen、policy-unseen 四种 split；主表同时给 exact、coverage、F1、invalid/abstain，并按 SQL group、operation、source 做 macro averaging。将 standard split 作为 leakage diagnostic。
3. **加入 human semantics audit。** 对全部 requests 或至少每类 stratified sample 进行 blinded human annotation：所需 tables、可能 alternative interpretation、是否需要 clarification、以及 policy active profile。将 program-level certificate 与 human-level intended meaning 分离；有歧义的 item 不应继续充当唯一 gold。
4. **补最接近 baseline 的同条件实验。** 至少把 BM25、TARGET-style dense retrieval、一个现代 cross-encoder/LLM retriever 在同一 schema/request packet 上运行，区分“retrieving SQL-mentioned table”与“retrieving least sufficient table”。如果无法复现外部方法，也应给出 task-level incompatibility，而不是只列 citation。
5. **补 human/strong-model baseline 与 end-to-end attribution。** policy contrast 至少加入人类、symbolic parser、较强 instruction model；报告在相同 packet、相同 output protocol 下的 results。对 Qwen/Phi 的 invalid JSON、context length、key-map distraction 和 composition 分别做 controlled ablations。
6. **公开 external reconstruction recipe。** 提供 Spider/BIRD 版本 hashes、完整筛选清单、SQL digest 和可下载的 reconstruction script；若许可不允许分发，至少给出 reviewer 可独立获取并核验的 exact release/commit/row IDs。当前补充包的 `original/` 只有 derived indicators，无法独立重算 Section 5 的核心数字。

### 建议增强

7. 将 `whole table`、exact answer、tolerance、placeholder parent、access cost 的选择作为 benchmark configuration，并增加 column-level 或 cost-aware variant；不要将一个 normative target 说成唯一 retrieval utility。
8. 在 abstract 中同时报告 target-unseen 的 38.1% 与 standard 91.0%，或者至少在第一页明确 91.0% 是 repetition-rich split 的结果。
9. 对 Table 2 的 `n`（raw exact count）和 `Exact/ Cover`（operation-weighted percentage）再加一列分母说明；现在数值如 Qwen `n=90, Exact=23.7` 易被误读为不一致，虽与 caption 和 Appendix Table 6 可解释地一致。
10. 对 106 changing / 27 invariant cases 展示每个 schema/operation 的分布及 confidence interval，并把 formula 失效的 constant-report 控制单列，而不是只在 prose 中提醒。

## 6. 优点与可保留部分

* formal sufficiency target、per-table witness 与 projection argument 是比 reference-SQL table list 更强的 retrieval semantics。
* coverage guarantee contrast 保持 question/SQL 不变，因果对照非常清楚；106/133 changing cases 是有说服力的 controlled result。
* lexical selector 的 seen/unseen discrepancy、F1 tie、position-vs-policy contrast 和 answer-mask experiment 相互呼应，能够指出普通 overlap score 和真实 downstream utility 的脱节。
* limitations 诚实披露 synthetic construction、AI-only review、small quantized models、contract-relative labels 和 external-data selectivity；补充 ZIP 的 checker/controller 也使 artifact 可运行。
* 我没有发现已证实的核心算术错误。独立运行的 release checks 与作者 headline counts 一致，故审稿意见主要是 claim validity、NLP relevance 和 external generalization，而非实现崩溃。

## 最终推荐

**Weak Reject（2/5），信心 0.78。**

如果 ACL 允许偏数据库语义、benchmark design 或 reproducibility track，本文的 formal task 和 artifact 值得进入讨论；但按普通 NLP long-paper 标准，当前证据更准确地支持“一个严谨但高度 constructed 的 table-sufficiency diagnostic”，还没有支持“可泛化的语言理解 benchmark”或对现有 table retrieval 方法的实证结论。优先完成 human semantics audit、独立组合 split、同条件 retrieval baselines 和 external reconstruction 后，论文有机会提升到 Borderline/Weak Accept；仅增加更多小模型或更多 synthetic prompts 不会解决核心问题。
