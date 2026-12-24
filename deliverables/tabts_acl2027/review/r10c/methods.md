# ACL/ARR 匿名审稿：TAB TS: When Does a Time-Series Report Need Different Tables?

## 总评与推荐

**推荐：2 / 5（Weak Reject）**。把 table retrieval 从“SQL 中出现过哪些表”改成“在明确的数据 contract、报告解释和 coverage guarantee 下，哪些 whole relations 是最小充分输入”，是一个清楚且有研究价值的 framing。稿件还提供了 witness、sufficiency argument、可抽查的 cards 和相当完整的重放包；我独立重算了核心标签的主要计数，没有发现表格的机械算术错误。

但当前证据支持的是一个**作者定义的、固定 interpreter 上的 synthetic diagnostic**，尚不足以支持更广的“benchmark 衡量真实 table-retrieval 能力”或“least-set supervision 改善实际 answering”的含义。最严重的问题不是某个数字错，而是三层 estimand 被混在一起：

1. 对固定 Python interpreter 的 worst-case dependency 证明；
2. 对一个经过 model-outcome screening、重复 operation/schema 的 400-item collection 的 selector score；
3. 对两个 AI-authored implementation 在一个特殊 missing-table adapter 下的 answer utility。

这三层分别可以成立，但后两层不能作为第一层的外部效度证据。若把论文明确收缩为“可审计的 dependency certificates 和 contrast-set diagnostic”，补充独立、未筛选的 held-out schemas/tasks，并把统计量改成描述性而非近似推断性结果，论文会明显更强。以目前的 claims 和 evidence，我的把握度为 **0.78**。

## 1. 论文声称了什么

原文的核心 claim 是：给定请求的一个指定解释、数据 contract 和 interpreter，不能只从 reference SQL 的表名判断 retrieval set。应该寻找一个 least set \(K\)，使得任何满足 contract 的 database 上，输出只由 \(D|_K\) 决定；同时为每个 \(t\\in K\) 提供只改动 t 的两数据库 witness，使 accepted answer sets 不相交（pp. 2–3, Appendix A pp. 11–12）。在 two-directory coverage contrast 中，作者进一步提出 \(K_U=K\\cup(E\\cap\\{U\\})\)，并报告 133 个 request 中 106 个因为 documentation guarantee 改变了 required set（p. 4）。

实验主线有三条：

- 400 个、六个 relational schemas、30 个 operations 的 synthetic core benchmark；
- lexical/BGE/E5/transfer selector 与 Qwen3-4B、Phi-4-mini 的 one-turn selection 和 dated-document reading；
- 对 Spider/BIRD 的受控 reporting-rule extension，以及 v4.6 上六个 AI-authored programs 的 masked answering replay。

论文最有力的实证观察是：在 budget=3 时，134 个 request 同时存在一个 sufficient 和一个 insufficient selection，且二者对 SQL table-name F1 完全并列（p. 5, Appendix C）。这确实说明 SQL-overlap 不是 dependency correctness 的充分指标；但它并不自动说明 least-set labels 在自然任务或任意下游执行接口上更有用。

## 2. 贡献的优点

第一，定义比“相关表”更精确。作者区分了 sufficiency、necessity 和 output-label dependency，也明确承认 interpretation 是前提，而不是从 English request 自动获得的真理（pp. 2–3, Limitations p. 8）。把展示字段、membership filter、denominator、grouping 和 time-window dependency 都放进定义，是对 table retrieval 评测中常见 SQL-derived label 的有价值纠正。

第二，实验不是只报告一个 aggregate score。文章包含 policy reversals、current-versus-previous measurement swaps、paragraph-order controls、date reassignment、schema transfer、masked answer replay，以及对 wording ambiguity 的独立审计。这种 contrast-set 思路与 [CheckList](https://aclanthology.org/2020.acl-main.442/) 的行为测试取向相近，但本稿把 contrast 绑定到 relation dependency，方向是合理的。

第三，release package 的可审计性好。evaluator/tools/cards.jsonl 记录 parse、read set、omitted-table justification 和 witness locators；两个 ZIP 分开提供 data/software；check_release.py 能复核 labels、SQL/rows 和 editions 的一致性。我的独立算术核算与作者报告一致：按唯一 request 去重后为 400 条，required memberships 为 1,010；各 source 为 179/142/138/225/183/143；required set 大小分布为 252 个 size-2、101 个 size-3、32 个 size-4、15 个 size-5，因此 size≤3 恰为 353。这个核算支持内部 bookkeeping 的可信度，但不能证明 label semantics 或外推结论正确。

## 3. 方法重建与形式论证检查

### 3.1 形式定义本身基本成立，但作用域很窄

若 \(A(D)\) 是 interpreter output 的 accepted responses，且 \(S\) 只观察 \(D|_S\)，则“输出只依赖 \(D|_K\)”确实给出 sufficiency。若对每个 \(t\\in K\) 都有一对 admissible databases 只在 t 上不同、且 accepted sets 不相交，则任何 sufficient set 都必须包含 t；因此在这两个条件都被证明时，K 是 least set。这部分逻辑没有明显的数学反例。

但是文中把它称为 certificate 时，证据主要仍是人工写出的 source-wise code inspection 加 finite witness search。Appendix A 自己承认“finite checks cannot prove its sufficiency on every admissible input”（p. 12）。也就是说，witness 只能证明必要性；充分性依赖作者是否完整枚举了 interpreter 的所有 consumed attributes、branch、rounding、tie-break 和 hidden state。当前 package 没有给出可由独立 checker 自动验证的 symbolic proof 或 program-slicing proof。更准确的措辞应是“auditable certificate/argument”，而不是让读者理解成 fully machine-verified proof。

### 3.2 input domain 和 accepted output 是结论的一部分

Appendix A 把 row order canonicalization、binary64 values、finite well-formed responses、rounding tolerance \(5\\times10^{-5}\)、empty list 和 null semantics 都写进 domain（pp. 11–12）。这让 theorem 可执行，但也意味着 required set 不是 request 的 intrinsic property，而是“request × contract × interpreter version × accepted-output interface”的 property。比如显示 driver/model name 时 drivers 必须进 K；如果输出只允许 IDs，或者 schema metadata 已带 display name，K 会立即改变。p. 8 的 limitation 已承认这一点，但 abstract 和 title 的措辞仍容易让读者把 required tables 当作一般事实。

一个具体反例是作者自己在 p. 4 给出的 constant report：即使 U 允许缺失，membership filter 不改变任何 output，U 也不应因 Eq. (1) 自动成为 necessary。Eq. (1) 只能作为在“addition witness 成功”的局部规则，不能作为 coverage relaxation 的普遍定理。本文对 106 个 addition 给了 deletion witness，因此这些实例可能正确；但应把公式明确标为 conditional proposition，并在 theorem statement 中写出 non-constant/change-sensitive 条件，而不是只在段末口头补充“could fail”。

### 3.3 可构造的 sufficiency 反例

假设一个 request 的当前 implementation 在现有 records 上只使用 telemetry 的 pressure 值，但在某个 admissible database 上，machines.model 的空字符串触发了 output-format branch，或一条未知 status 触发了 fallback denominator。若 source-wise audit 没有把这个 branch 计入 consumed attributes，当前 finite witnesses 仍会全部通过，然而宣称的 K 在全 domain 上不 sufficient。这不是说我已经在 package 中找到了该 branch，而是说明“所有 fixed tests 通过”不能排除它；文章在 p. 3 和 Appendix A p. 12 已承认 finite agreement 可被 lookup table 伪造。作者需要把每个 operation 的 semantic slice 变成独立可检查的 proof obligation，或者把 claim 退回到 released finite domain，而非“all admissible D”。

### 3.4 witness 的现实含义

只需存在一个可行 deletion/perturbation 就判定 table necessary，是合理的 worst-case robustness 定义，但不是 expected utility 或 cost-sensitive retrieval。p. 8 也承认 missing keys may not be realistic for a particular database。于是一个极少发生、业务上不可能的 contract-permitted event 可以把 table 从 optional 推成 required。论文可以这样定义，但应在主结论中把“worst-case required”加粗说明，并与“多数实际 exports 需要”严格区分。

## 4. 数据构造与统计设计的主要问题

### Major concern 1：collection 不是自然样本，且开发过程对模型结果有 conditioning

400 项并非独立、自然抽样的 requests。p. 2 和 Appendix B p. 13 说明它们来自既有 task pool；先按 model outcomes 做 difficulty screen，再保留 245 selected、148 unselected，并用 7 个 coverage tasks 替换单表任务。请求、operation、SQL group、schema language、answer profile 都重复；五个 snapshots 只有 341 distinct answer profiles。作者在 Limitations p. 8 承认“all 400 core requests are constructed”“prior difficulty filter and subsequent revisions were known to developers”。

这对内部 diagnostic 没有致命影响，但对 benchmark 的总体数字影响很大。某个 repeated wording 或 schema-specific phrase 可能使 lexical selector 学到 target，而不是学会 dependency reasoning。作者自己已经给出证据：留出 broad operation groups 后，exactness 从 91.0% 降到 81.4%；留出 distinct target 的 16 folds 后，lexical selector 只有 38.1%（p. 5）。这实际上削弱了主表的“高性能”叙事，而不是一个可以放在正文末尾的附带 caveat。

**必须修改：**把 target-held-out 或 schema-held-out 设为主结果；把 91.0% 改成 in-distribution/familiar-target diagnostic；提供一份在 screening、wording revision 和 label development 之前冻结的 independent task pool。若没有这样的 pool，全文应明确说是 stress-test suite，不应与一般 benchmark accuracy 并列。

### Major concern 2：selector baseline 太弱，无法建立方法比较结论

核心 learning baseline 是 per-table TF–IDF ridge、BGE/E5 embedding ridge、一个 transfer ranker，以及两个小型 local instruction models（pp. 5–7, Appendix C pp. 16–17）。没有与近期 table/schema retrieval systems 的 matched implementation 直接比较，也没有一个独立的 strong structured baseline（例如 SQL AST/table-column dependency analyzer、join-graph model 或 constrained set optimizer）。Related Work 列出 TARGET、REaR、CORE-T、JoinGR、BEAVER 等，但本实验并没有把它们放入同一 protocol。

这使得“models fail to read policy”只能说明当前几个 baseline fail，而不是说明任务本身对现代 systems 的难度。尤其 Qwen/Phi 看到的是长、重复、人工构造的 packet，且严格 JSON invalid 计零；后文把 parser + separately elicited profile reader 组合起来就可解大部分 cases（p. 6）。这更像 interface/formatting stress test，而不是 end-to-end retrieval capability 的上限估计。

**必须修改：**至少加入一个不依赖 wording shortcut 的 symbolic baseline、一个强 schema-retrieval baseline 和一个适当的 constrained LLM protocol；报告 computation budget、prompt length、invalid-output sensitivity，并把 local-model failures 从核心 scientific conclusion 中降级为 case study。

### Major concern 3：统计区间不能当作一般化不确定性

作者对 30 个 operation-level differences 做 10,000 次 bootstrap，并把 2.5/97.5 percentiles 报为 paired intervals（Appendix C p. 16）。文中同时承认 schemas、questions、vocabulary、SQL groups overlap，不能把它们当作 independently trained systems。这个区间可以描述“在这 30 个 operation weights 下重采样的敏感度”，但不是对新 tasks、new schemas 或 population accuracy 的 confidence interval。

一个简单反例：若 30 个 operation 都复制同一个 underlying report body，只改变 operation name，operation bootstrap 会产生看似稳定的窄区间，但 effective sample size 仍接近 1。当前 suite 虽不是完全复制，但 341 answer profiles、重复 SQL/operations 和 shared schemas 使同样的问题真实存在。论文应把 interval 统一命名为 descriptive operation-resampling range，另外给出按 schema、answer-group 和 target-held-out 的 cluster bootstrap 或 permutation test；若样本过少，就不要用显著性语言。

### Major concern 4：least-set 到 answer utility 的因果链没有被识别

第 4.1 节把 two frozen AI-authored programs 在 v4.6 上的 answer grade 从 183→235、251→308 作为 least-set supervision 的 practical effect（p. 5）。但同一段落明确说明：这些 gains 在给 selected records 生成 placeholder parent 时出现；“supplying only empty headers for unselected tables erases both gains”（p. 5）。Appendix C 还说明六个 programs 来自同一 model family、同一 practice package，reader 可按 task ID branch，且 replay 不验证 authors' access history。

因此这不是 retrieval method 的一般 answer improvement，而是一个 highly interface-specific adapter result。可构造的反例很直接：消费者不能把 missing parent values 从 selected keys 推断出来，或需要 schema-complete empty tables；此时 least-set 的 52/57 extra answers 消失。论文承认这一点，但 abstract “At a budget of three, 353 requests can be answered reliably”仍把 coverage existence 与 downstream reliability 混在一起。

**必须修改：**把 selection score、answer score、adapter-specific execution score 分成三个 endpoint；在至少三种 missing-input interfaces（strict fail、empty-header、key-only placeholder）下分别报告；不要把 183→235 解释为 least-set 的一般 causal gain。

### Major concern 5：external Spider/BIRD 结果有强烈 post-selection 和 intervention dependence

external diagnostic 先筛选 integrity-stable questions 和 foreign-key mappings，再按 observed role changes 选择案例；论文明确说 sample is selected on observed answers，class mix/difficulty 不代表 prevalence（p. 7）。对于 C/D cases，作者人为删除 directory keys 或 unreferenced keys，并用一条新 reporting rule 改写 eligibility。这个设计可以证明“这种 failure mode 能在已有 schema 中出现”，但不能估计现有 Spider/BIRD 中它的频率，也不能作为 natural benchmark validation。

此外，Spider 原始目标是 cross-domain text-to-SQL generalization（[原论文](https://arxiv.org/abs/1809.08887)），RelBench 是 relational predictive benchmark（[RelBench](https://arxiv.org/abs/2407.20060)），BEAVER 则使用 enterprise text-to-SQL logs（[BEAVER](https://arxiv.org/abs/2409.02038)）。这些工作与本稿的 dependency-certification task 不同；当前 Related Work 只列名，未给出 matched task/metric comparison，因此不能把 external result 写成对 existing benchmark 的直接改进。

## 5. 独立核算和可复现性判断

我只使用冻结 submission directory 中的 PDF/text、两个 ZIP 和公开文献，没有查看其他项目文件、历史评审或身份信息。

1. 将 data archive 解压到独立 /private/tmp，使用软件包自带的 check_release.py 检查，得到 Software and data verified 117 418，并通过 labels、SQL、rows、edition consistency、raw reply/interface checks。
2. 不依赖 summary table，直接读取 evaluator/tools/cards.jsonl，按唯一 request ID 去重。得到 400 requests、1,010 read memberships；按 source 得到 azure-pdm 179、bdg2 142、rel-event 138、rel-f1 225、rel-hm 183、rel-stack 143，与 Table 1 完全一致。
3. 直接按 read-set size 统计，得到 252 个 size-2、101 个 size-3、32 个 size-4、15 个 size-5；size≤3 为 353，与 abstract/p. 5 一致。

这说明 release bookkeeping 和报告数字在内部一致；它不验证 request 的 naturalness、semantic parse 是否唯一、sufficiency argument 是否覆盖所有 admissible databases，也不把 AI review 变成人类 judgment。原文 p. 2 已承认没有 independent human judgments of clarity；Appendix B.1 p. 15 的审计也明确这些是 AI panels，不是 analysts。

## 6. 对 correctness、originality、significance 的判断

### Correctness

在作者明示的 fixed interpretation/domain 下，least-set 定义、witness necessity 逻辑和核心计数看起来正确；我没有发现可证伪的表格算术错误。最主要的 correctness concern 是 scope overstatement：finite witnesses + code inspection 不是对全 admissible domain 的形式化 proof；Eq. (1) 不是无条件 theorem；“reliably answer”也超出 selector label 本身能够证明的范围。

### Originality

把 table dependency 定义成 worst-case information sufficiency，并将 inclusion witness 与 SQL overlap 分开，具有原创性。它与 query determinacy/update independence 的数据库思想有关，也与 behavioral contrast testing 相近，但将其做成 retrieval benchmark certificate 是一个有辨识度的组合。原创性成立不依赖 400 个 request 是自然样本。

### Significance

对 schema/table retrieval 评测很有潜在意义，特别是 p. 5 的 134 mixed F1 ties 直观揭示了 reference-SQL F1 的 blind spot。可是实际意义目前被 synthetic construction、固定 interpreter、selection bias、弱 baseline 和 adapter-specific answering 限制。若作者不收缩 claim，显著性证据不够；若把目标改为“auditable diagnostic for worst-case relation dependency”，意义会更可信。

## 7. 最强反例与最小复现实验

### 最强反例

构造一个与作者 contract 一致但自然度更高的 schema：facts 有 child foreign key 到 directory，请求只返回 facts 的 count，document 保证 directory complete。若目录缺少 display attributes 并不会影响 count，则 directory 不应进入 K；一旦 output contract 加入 label，K 又必须加入。两者的 English request 和 SQL 可以完全相同，仅 output schema/contract 不同。这个反例不否定作者的 formal definition，却直接显示 K 不是 question 的 intrinsic label，也显示 SQL-derived label、least-set label 和 answer utility 是三个不同 target。

更针对本文实验的反例是：保留同一 selected table set，但把 answer interface 从 key-only placeholder 改为 strict missing-parent failure。根据 p. 5，least-set training 的 52/57 extra answer gains 应消失。若 gain 消失，说明该实验测到的是 adapter compatibility，而不是 retrieval set 的普遍因果价值。

### 一周最小复现

只取 q001–q400 的 cards 和 evaluator，做三个 independent checks：

1. 对每个 q，自动从 full interpreter 做 semantic dependency slice，并和 cards 的 read/omitted 逐项对比；
2. 用 fresh generated populations（不使用 development seeds）做 one-table mutation，测 witness 是否仍覆盖每个 membership；
3. 对 v4.6 的两个 programs 在 strict-fail、empty-header、key-only placeholder 三种接口重放，分别计算 selection exactness、coverage、answer exactness。

支持作者结论的标准应是：semantic slice 与 cards 在所有 tasks 上一致；fresh populations 上不存在 new false omission；least-set 的 answer gain 至少在两种非 placeholder-specific interface 下仍存在。若只在 key-only placeholder 下有 gain，应把 practical claim 限定到该 interface。

## 8. 必须修改、作者已处理和可选增强

### 必须修改（影响 recommendation）

1. 把 contribution/claim 明确拆成 fixed-interpreter worst-case certificate、selector diagnostic、downstream answer utility 三个 endpoint。
2. 将 91.0% 等 familiar-target 数字降为 diagnostic，主文突出 target-held-out/schema-held-out；至少报告按 schema/target cluster 的 uncertainty，不能把 operation bootstrap interval 当一般置信区间。
3. 明确 Eq. (1) 的条件和 counterexample；把 106 additions 的 witness evidence 与“公式普遍正确”分开。
4. 增加强 structured/schema-retrieval baseline，或承认当前只比较简单 lexical/embedding/local-model baselines。
5. 对 masked answering 的 adapter 依赖做三接口 ablation，删除“reliably”这类超出证据的措辞。
6. 将 AI reviewer agreement 明确标为 model-only wording audit，不得作为人类 clarity evidence。

### 作者已经处理的局限（不应重复要求）

作者已经在 p. 2、p. 3、p. 8 和 Appendix B/C 诚实写出：constructed requests、无独立 human clarity judgments、interpretation dependence、finite checks 不能证明全 domain、synthetic/intervention records、local models、source programs 可能错、adapter dependence、selection bias 和 no prevalence inference。这些是优点；问题在于主叙事仍比这些 limitation 更强，而不是作者完全没有意识到它们。

### 可选增强（不应作为拒稿唯一理由）

- 增加 human analyst study，哪怕是小规模 blinded annotation，直接测 task interpretation ambiguity。
- 将证书转成 SQL/Python program slicing 或 SMT/property-based checker，使 sufficiency argument 可独立重放。
- 公开一个真正 schema-held-out 的 task collection，以及 column-pricing/access-cost 版本的 objective。
- 报告 runtime/access cost；当前“least”只按 relation count，不代表 latency、metadata、column pricing 或 caching（p. 8）。

## 9. 最终判断

这是一个有清晰核心 idea、内部审计扎实、指出 SQL table-F1 盲点的 benchmark/diagnostic paper。它的 strongest result 是定义层面的：在指定 interpretation 下，reference SQL table overlap 无法表达 worst-case input sufficiency。可是当前实验集合和 baselines 不能支持更强的自然任务泛化、模型能力排名或 downstream answer improvement 结论。由于这些不是局部措辞问题，而是 dataset estimand、formal scope、statistical unit 和 practical endpoint 的结构性错位，我给 **2（Weak Reject）**，把握度 **0.78**。

