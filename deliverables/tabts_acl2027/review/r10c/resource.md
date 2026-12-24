# ACL/ARR Resources & Evaluation 独立评审（R10C）

## 总体判断

本文最强的贡献不是“又一个 table-retrieval 数据集”，而是把“某张表是否真正需要”定义为一个可审计的 sufficiency 问题：对每个纳入表给出只改变该表的 separating witness，并对保留表给出 projection/sufficiency 论证；随后把 coverage guarantee、文档阅读和执行答案三个环节拆开。这个 framing 有研究价值，且资源的工程质量明显高于通常的 benchmark release。

但当前证据更适合支持“受固定 interpreter、固定 data contract 约束的 controlled diagnostic”，不足以支持一个具有自然语言外部效度、可用于泛化排名的通用 benchmark。400 个 core request 全部 constructed/generated，经历过基于模型结果的筛选，30 个 operation 在六个小 schema 上反复出现；作者自己报告只有 24 个 distinct targets，主 split 的 91.0% lexical exactness 主要来自已见 target，逐 target holdout 只有 38.1%（论文 p.5）。没有独立 human semantic validation，也没有真正隐藏的 test set。因而我给：

**Recommendation: 3 / 5（Borderline），把握度 0.75。**

若按 R&E 允许“形式化、可审计的诊断资源”来定位，本文有接收可能；若按可泛化的自然语言 benchmark 来定位，我会 Weak Reject。足以改变录用判断的首要问题是：作者没有证明这些 English requests 的 intended interpretation 与真实分析者一致，也没有给出一个防止公开 labels/certificates 被直接查表的 evaluation protocol。

## 我核查了什么

我只使用了 submission 目录中的 `required.pdf`、`required.txt`/TeX、两个 ZIP 和 ZIP 内文件。

1. 在 `/private/tmp` 将 `TabTS-5.0-data-local.zip` 与 `TabTS-5.0-software-local.zip` 解压到同一根目录，运行软件自带的 `check_release.py`。结果为：`Software and data verified 117 418`，两版 cohort/labels/SQL/rows/original panels 一致，selection/practice/panel 的 wire checks 通过。
2. 运行 `evaluator/check.py --out ... --verify`。结果包括 400 tasks、129 constructed checks、两版各 133 policy requests、106 changing/27 invariant，selection/practice archives、manifests、grading 和 invalid-case checks 均通过。
3. 做了一项独立复算，没有调用模型或执行 solver code：直接读取 staged controller 的 `tables/rel-f1/{races,results,constructors}.csv`，按 q075 的公开 prompt 过滤 2000--2022、按 constructor-month 聚合 `laps`、保留每月至少 3 条和每组至少 4 个月，再计算 `statistics.stdev`。得到 `Team5, month_n=276, volatility=5.9676`，与 `work/5.0/controller/reference.jsonl` 的 q075 完全一致。
4. 直接从 `evaluator/tools/cards.jsonl` 复核 400 个 core cards 的 least memberships：`1,010` memberships，恰有 `252` 个 request 需要两张表，与论文 p.3/Table 1 相符。

因此，当前没有发现资源包中可复现的直接算术错误、manifest 错误或接口不一致。上述通过只证明 release 与其定义的 interpreter/fixtures 一致，不证明 English interpretation、外部效度或结论对真实数据库成立。

## 最强贡献

### 1. 把 table selection 从 query overlap 改成可证伪的 dependency claim

论文的定义明确区分了：reference SQL 提到的表、在指定 contract 下计算答案所需的表、以及某个实现可能顺手读取的表。每个必要表用“只改该 relation、accepted response sets 不相交”的 witness 排除；充分性则要求输出只依赖所选 projection。这个 lower/upper-bound 分解比单纯报告 table-F1 更有解释力，且论文还展示了 134 个三表预算下 F1 相同但一个 selection 不足的例子（p.5）。

### 2. coverage 文档的 controlled contrast 设计是有说服力的

保持 question、schema 和 SQL 不变，只改变某个 directory 的 coverage guarantee，在 133 个 request 中改变 106 个 least sets；再用 dated profiles、paragraph order 和 active policy 做 contrast。这个实验确实能把“是否读懂 guarantee”与“是否找到了 core tables”拆开。论文没有把 Qwen/Phi 的失败夸成普遍模型定律，并承认 parser/controller 给定正确组件后可以通过，这一点是诚实的。

### 3. 资源可审计、可复核

两个 ZIP 分离 data/software，包含 schema、guide、wire checks、cards、witness locators、fixed panels 和 grader。`START.md` 明确要求 solver 一次只接收一个 packet，`DATA.md` 明确标出 synthetic records、公开 labels、缺失的 upstream archives 和模型权重。软件包还保留了失败、invalid reply、历史版本和 sensitivity，而不是只发布成功数字。这是很好的 resource hygiene。

## 主要问题（按严重性排序）

### 1. 核心标签是代码/解释器内生的，没有独立的语义有效性证据（Major）

论文的 upper bound 只证明“对作者选定的 parsed request、guide、contract 和 Python interpreter，K 是 sufficient”；Appendix A 也明确说不同 English interpretation 可产生不同 set，Limitations（p.8）承认 certificates 可以 certify a mistaken interpretation。400 个任务又全是 constructed，且 p.2 说明开发中使用了 model-outcome screening；p.14--15 的 wording audit 是 GPT-5.6-Luna panels，不是 human judgments，作者明确承认这一点。两 panel 对 43 个 missing-field controls 共同 flag 的只有 16 个，且 racing 中把 glossary 提及的 qualifying table 当成“清晰”的 28 个答复全部包含该表。这不是清晰度的独立验证。

这不是一个小的 presentation issue：table need 的标签完全依赖“问题究竟在问哪一种 measurement/grouping/eligibility”。如果真实 analyst 会按另一种合理读法理解，witness 仍然可能数学正确，但 benchmark target 就错了。至少应有独立人类 annotator 的 blinded interpretation/ambiguity study，报告 inter-annotator agreement、争议样例和 adjudication；否则应把所有 claims 明确降格为“formal interpreter benchmark”，而非 English request benchmark。

### 2. 样本不是独立、自然或代表性的 evaluation set（Major）

论文 p.2 明确写出：早期 difficulty screen 以 model outcomes 保留 251/400，v5.0 由 245 selected、148 unselected 和 7 replacements 组成；operations、phrasing、labels 和 schema-specific language 反复复用，五个 snapshot 只有 341 distinct answer profiles。p.5 又承认只有 24 个 distinct targets，lexical selector 对已见 target 做到 330/353，但对其余 47 个为 0；逐 target holdout 的平均 exactness 只有 38.1%。这说明 91.0% 不是新 combination 或新 schema 上的能力估计，而很大程度是 target/template memorization。

作者已经做了有价值的 diagnostic（operation holdout、target holdout、repeated-structure analysis），但这些结果反过来削弱“benchmark 能评估泛化”的表述。当前资源更像一个 fixed diagnostic collection；若保留 benchmark 这个名字，需要一个开发/公开/隐藏的独立 task family，按 schema、operation、target 和 wording 去重后再评测，且不能由早期 model outcomes 决定进入与否。

### 3. 发布包公开了答案、cards、witnesses 和历史预测，不适合直接作为 leaderboard test（Major for usability）

`TabTS-5.0-data-local.zip` 的 `evaluator/tools/cards.jsonl` 直接记录每题的 parsed operation、`read`/`omitted` tables 和 witness locators；evaluator/controller 还包含 reference answers、fixed panels 和 scoring plans。`START.md` 要求把整个拷贝保持 private，`evaluator/README.md` 也警告它 includes solutions。论文 p.14 承认 competition 需要 undisclosed evaluation inputs/access controls。

这对“可审计的开放诊断”是合理取舍，但对标准 benchmark usability 是实质缺口：任何拿到 release 的系统都能按 q-id/cards 查表，不能把该包的 exactness 与新模型的真实能力混在一起。应至少提供一个不含 labels/cards/witnesses 的 public-train/dev 包和一个由作者保管的 hidden evaluation service/held-out archive；若坚持 open diagnostic，应在标题、摘要、README 和推荐用法中明确“不是 leaderboard/泛化测试”。

### 4. 外部验证是选择性的、依赖未随包提供的第三方输入（Moderate/Major）

Spider/BIRD 部分只检查 restricted fragment，且作者在 p.7 说案例是“chosen after inspecting the interventions”；只给 202 Spider programs、519 个 BIRD eligible programs 中 7 个同时通过两个 screen 的例子。`original/README.md` 和 `external/README.md` 明确不包含 original questions、SQL、databases、model weights，需要另外下载并遵守第三方条款。结果可作为 sanity check，但不能作为广泛 external validity 或 coverage claim。应提供预注册/固定的全量筛选清单、独立 holdout 及完整 source-version manifest；否则把该部分定位为 post-hoc illustrative validation。

### 5. “系统难度”证据窄，不能推出当前模型生态中的总体结论（Moderate）

主实验是 TF--IDF/BGE/E5、Qwen3-4B 和 Phi-4-mini；权重不随包提供，`study/audit/local4/README.md` 还说明 Metal preflight 曾失败，记录实验使用了 CPU build，跨 backend 不保证 byte-exact。论文 p.8 自己说不推断 best attainable accuracy、deployment frequency 或 unseen business rules，这个限制是合理的；但摘要中“benchmark”及低分结果容易被读作普遍能力结论。应将模型结果进一步降格为 baselines/diagnostics，并提供不依赖特定本地 backend 的 reproducible evaluation protocol。

### 6. certificates 的适用域被限制在作者的 contract/interpreter，不能泛化成数据库理论结论（已合理披露）

Appendix A 的 domain 包括 finite bags、canonical row order、finite binary64 和 fixed Python reader；作者明确不声称任意 SQL/浮点实现等价，且 `DATA.md` 明确 generated records 可 historically implausible。这个边界本身不是错误，反而是论文的诚实之处；但标题/结论应避免让读者把 “least table” 理解为 schema-level 或 query-level universal dependency。尤其 policy formula `K_U=K∪(E∩{U})` 依赖 explicit membership rule 和 complete-coverage contract，不能直接搬到有 duplicates、nullable FK、many-to-many 或 unknown semantics 的真实 export。

### 7. redistribution/licensing 仍未闭合（Moderate）

`DATA.md` 明说该匿名 copy 不授予 third-party data/software/model/generated-output 的新 license，作者须在 release 前确认权利。由于包还包括 archived model outputs、源 benchmark-derived comparisons 和 fixed controller artifacts，这不是可忽略的 README 细节。接收前至少应给出明确 license/attribution 清单、哪些文件可公开、哪些只能由 reviewer/evaluator 使用，以及 model-output redistribution 的依据。

## 明确的硬错误、缺失证据与已合理界定的限制

### 未发现的明确硬错误

在本次只限 submission 的检查中，未找到可直接推翻数字的硬错误：release check、manifest/interface checks、两版本一致性、400/133 的数量和 q075 独立复算都通过。不能把作者自己承认的 synthetic data、fixed interpreter、公开 labels 或缺少 human judgments 误写成“算术错误”。

### 必须补的证据

1. 独立 human semantic validation，特别是 43 个 missing-field controls、racing glossary/qualifying ambiguity 和 q285/q286 等已知 disagreement。
2. 预先冻结、去重且不受 model-outcome screening 影响的 hidden target/operation/schema holdout；至少报告按 distinct target、operation、SQL group 和 wording family 的结果。
3. 一个 label-free evaluator release 与一个真正隐藏的 test protocol，避免 `cards.jsonl`/witness/reference 让 benchmark 退化为查表。
4. 完整的 third-party source/version/license manifest，或将 Spider/BIRD 部分明确标为 illustrative post-hoc evidence。

### 已经合理界定的限制

作者已明确承认：interpretation 可能错、AI review 不是人类调查、400 core requests 是 constructed、generated records 可能不真实、external data 需要另取、whole-relation access 不等于 column pricing/cache/approximate answer、两个本地小模型不能代表最佳 attainable accuracy。这些部分无需再做泛泛的 limitation list；关键是让标题、摘要和资源用途与这些边界保持一致。

## 录用判断与最小修改路径

最强的录用理由是 formal certificates + controlled coverage contrasts + unusually auditable release；最强的拒稿理由是没有独立语义金标准、样本高度重复/筛选、且公开包泄漏完整答案，导致 benchmark 的外部效度和可用于真实 model comparison 的资格不足。

若只做最必要的修改，我要求：

- 将 contribution 和 evaluation 明确改写为“fixed, interpreter-scoped diagnostic resource”，不暗示自然语言泛化或当前模型总体能力；
- 补一组真正独立的人类 interpretation/adjudication 结果，或至少把 ambiguity 作为正式标签而不是仅附录警告；
- 发布无 labels/cards/witnesses 的 evaluator-facing split，并明确 hidden test 或承认没有 leaderboard 语义；
- 对 external studies 和 redistribution rights 给出可执行的 source/license manifest。

在这些问题解决前，我维持 **3 Borderline（把握度 0.75）**，而不是更高分。资源工程质量足以避免 Strong Reject，但上述语义与评测边界足以阻止我给 Accept。

## 可核查的公开来源

- Spider 原始论文与公开数据入口：[ACL Anthology D18-1425](https://aclanthology.org/D18-1425/)。
- RelBench 公开论文版本：submission `refs.bib` 所列 [arXiv:2407.20060](https://arxiv.org/abs/2407.20060)。
- 资源包中的上游来源和固定版本链接见 `/private/tmp/r10c-review.mhyB3R/root/original/README.md` 与 `external/README.md`；这些文件明确说明原始问题/数据库未随 release 分发，不能把外部重建当作当前 ZIP 的 self-contained evidence。
