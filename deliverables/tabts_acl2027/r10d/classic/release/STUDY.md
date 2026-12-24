# TabTS · study replay

Keep this copy with the evaluator. It contains labels, predictions and answers. Use the separate selection input kit or an evaluator-issued answer packet for new runs.

Use unoptimized CPython 3.11.15, NumPy 2.4.6 and DuckDB 2.0.1. From the extracted directory run either command.

```sh
python -uB replay.py
python -uB replay.py --full
```

The first command verifies SHA256SUMS, extracts both tested editions in temporary directories and reconstructs model messages. For each included batch it checks message identity and reply routing, fits the selectors from stored input features, and compares fresh scores with the summaries under `expected`. The second command also executes leave-one-target-out and matched-size tests, including the expensive repeated fits. All commands use archived data, without network or execution of model output.

## What is measured

- The 4.6 study covers operation-held-out selection with multiple label sources, coverage, table count, operation-level resampling, same-operation pairs, the changing-document tests, probes and position controls.
- The 5.0 study runs the selector code again with the corresponding language inputs and feature files. It checks within-version and cross-version comparisons, broader operation splits and the earlier selection strata. The repeated fits in full mode exclude shared answer and SQL groups. See `code/triage/unseen.md` for the different estimands.
- The frozen generative batches in `expected/results/readers` have separate subdirectories by model, input type and parsing rule. The original run mixes a CPU core and Metal policy runs. A batch name is a dispatch group, not the input edition. Read core46 and doc46 as 4.6 and core50 and doc50 as 5.0. The two strict and outer-fence parses use identical recorded replies. The reconstruction of the current and earlier measurement prompts is in `code/triage/repeat.py`.
- The question contrasts under `code/focus` keep both measurement terms in a prompt. The field marked current, the order in which the two terms are listed, and on two schemas the governing directory guarantee, are separate choices. They share existing interpretations. They are additional development diagnostics.
- The matched controls in code/focus/single.md delete the clause describing an earlier report or reuse the original endpoint. In the resulting summaries, first and last give the position of the current instruction with both present. Both requires success under both orders. Each shorter case enters once. Each analytical contrast can have more than one endpoint pair. Grammar uses a symbolic reconstruction on the controlled text. A post hoc ceiling in focus/collision.py gives an oracle the pair identity and true document rule. If training-vocabulary unigram and bigram counts still coincide across different targets, no classifier seeing only those counts and that rule can distinguish them.
- The six AI-authored programs were frozen in two rounds. Their practice and withheld-data responses are included for rescoring under both input orders on the additional data. The replay checks raw answer and selection fields, including failures. It does not run the six programs or certify their access history.

## Matching inputs to the released edition

The full v5.0 model comparisons use the exact solver packets. Reuse the documented 200 policy-only probes only for the same model and identical text. In code/triage/decompose.py, recover the original responses, verify the coverage fields and compute a control for each proposed set. The deterministic reader knows the policy grammar. For each request, predicting both direct targets correctly with that reader is equivalent to getting the complete-coverage set right. Exhaust all 6,368 pairs of requests and proposed sets to verify this identity. A repeated correct selection with a supplied parser is therefore not independent evidence of language understanding. The behavior table counts identical and all-table responses only when the compared choices are valid. In weights.csv we first average packet-level exactness, coverage and validity within a request, a distinct policy text or an SQL group, then average those units equally. These are sensitivity measures, separate from passing every member of a block. Scoring both editions uses the same certificates. The controller checks label equivalence and the replay checks the fields and serialized payloads against messages in the v5.0 input archive.

A separate sensitivity test in code/triage/scope.md retains only the source's keys and foreign key declarations. The initial observation that motivated it came from inspecting the Qwen v5.0 core replies. original refers to the earlier Qwen run in the readers tree. In a scope comparison, global means the unabridged 5.0 message and scoped is the shorter message. Where a frozen set of replies is available, compare original responses without repairs, including paired changes and errors. The verification script audit/triage/verify_turns.py records the collection-side Nanobot replay used to check every submitted reply. It selects the batch before handing off to the original replay code. The portable scorer needs neither Nanobot nor model weights.

## Field and table-name controls

The input-only generators in code/focus/features.py and code/focus/catalog.py derive sentence-order pairs, a current-only condition and glossary or catalog insertions. We freeze the v5.0 training fold and compare predictions using stored BGE and E5 embeddings. The placement screen tries every table of each source in an explicitly nonbinding catalog note. This counterfactual has 1,732 placements for 400 reports. The racing analysis uses 19 endpoints with four insertions of equal whitespace length. A word-count match does not imply identical tokenizer lengths. The glossary and catalog tests are post hoc. The dense scorer asserts agreement with the original endpoint predictions. To regenerate features in an appropriately prepared model environment, see code/triage/encode.py and the pinned weight digests. Model parameters are omitted. No weights are required for the packaged replay.

## Additional checks

The challenge in code/review/challenge50 covers 36 complete-coverage cases and 24 with policies from edition 5.0. Rebuild the sample from all packets and compare the digest before regrading the three shuffled responses. These are three separate 5.6-Luna AI reviewer sessions on the same 60 cases. They are neither human respondents nor independent model families. One session left the directory response empty throughout. It receives zero credit for that field on all policy inputs. No interpretations have been rated for quantitative accuracy. Both agreements and reviewer objections remain available for inspection. The validation50 module reproduces only the fixed pool and presentation order. It contains no human responses.

A further audit in code/review/reading68 mixes the 400 original core packets with 43 pairs of controls. A single omitted field can lead to different required sets. Twelve fresh 5.6-Luna AI sessions in two panels each review a different packet of 81 requests. See design.md, task.md and the post-score adjudication.md. The replay checks the frozen files, reconstructs the inputs, matches replies by local ticket and regrades both ordinary and control cases. No humans provided these responses. The two inputs of any control pair go to different sessions within a panel. Do not treat either panel as infallible. In particular, a reviewer can endorse a request whose metric is missing.

The follow-up in code/focus/requirements.py considers all 47 distinct field-omission bodies and both direct guarantees where applicable. It recovers the supplied completions from the solver messages and checks the union of their table sets. It tests pairwise and simultaneous answer incompatibility on 13 complete starting populations. The fields and alternatives summaries include four same-set controls that did not enter the missing-information audit. For the practice example with the three child counts, rank the returned rows by anomaly_score before extracting the peak month.

The post hoc diagnostic in code/triage/labels.md holds the candidate selections fixed and changes only the reference for computing table F1. In expected/results/reading50, maximizers.csv counts optimal proposals at each size by exhaustive enumeration and a closed form. The file references.csv reports all three scoring targets across both editions and concordance.csv compares changes in score with the paired v4.6 answers. The field 'neutral' counts a tied F1 on a request where only one system succeeded. 'uninformative' counts a tied answer grade. The archived per-request answers come from the masked study.

The masked study uses version 4.6, with generation and original grading fixed for that edition. Regenerated choices in twelve conditions must match the frozen table lists before any answer is scored. A thirteenth condition supplies the certified set. The six reconstruction programs are provided as text for inspection in audit/review. The replay uses 18 answer archives and never invokes those programs. Under the primary adapter, missing parents are filled exclusively from selected keys and placeholders. Header-only files are a separate stress test that can violate constraints. See code/masked/plan.md for the outcome and audit/masked/adapter.py for the completion. The original plan hashes refer to the project tree, with this extraction covered separately by SHA256SUMS.

The joint endpoint requires every answer in both row orders on seeds 8011 and 8017. Process failures remain failures. The 6841 replay checks agreement with the earlier run. The original twelve primary archives match the collection digest in audit/masked/primary.sha256. That record also refers to a private timeout log and the earlier 180-second harness. The archived harness includes the subsequent historical rerun change described in timeout.md. The post hoc breakdown compares certified and declared training labels at fixed count three. All four other sources produce identical selections. Uncompressed UTF-8 record bytes exclude headers and do not measure inference cost. Readers saw the same question collection before these tests. They sometimes branch on IDs. The retrieval policy can also change the other requests sharing a batch. This is an interface-specific answer test.

## Boundaries

The test verifies the association and scoring of stored strings. It cannot verify inference hardware, training provenance or independence. The package uses the shared message renderer from the general message module. The outer archive manifest replaces workspace-only file hashes. Original message hashes and route checks are retained. Two separate exploratory batch systems, prefixed batch-, are excluded from the main one-turn comparisons. The generation harness in `audit/local4` documents the original runtime and is not needed for rescoring. Model weights and external data are absent.

For the external diagnostic, `external.py` reconstructs the selection of 1,163 cases, the three-role metric and the main comparisons from intervention indicators and stored reader outputs. It excludes repeated declarations of the same column mapping. The replay checks the 4,652 submitted Boolean strings and scores the 529-question role route from recorded decisions. It does not retrain external readers. No source texts, external SQL, answer contents, upstream records or private prompts are bundled. Consult `audit/exportqa` for protocols. To rebuild the intervention indicators and message hashes from authorized local sources, use the separate external reconstruction package.

This copy is for review within the authorized project. It grants no new license or redistribution of third-party data.

## Across collections

The two fits in code/triage/cross_catalog.py use either the other collection (across) or all other databases of the same collection (within). The thresholded fits and constant controls are labeled blind. The ranking comparisons labeled k are given the true least cardinality. Each prediction draws from the whole catalog, with all 1,896 Spider question-table pairs retained. The programs share questions and databases. In expected/results/cross_catalog/summary.csv, varies counts programs with different proposals across phrasings. The all_exact field counts programs correct on all phrasings. The other raw counts include every phrasing. The macro fields give equal weights to databases, programs and phrasings successively. A question with an empty least set is always covered.

To rebuild the input features from the Spider sources, run original/validate.py on those files as described in the companion archive. In a separate copy of this study's code directory, supply the same local pinned encoders as for v5.0. With the model environment active, use the commands below. Here folder is a new working directory containing queries.zip produced by original/regenerated/catalog. The last step writes results/cross_catalog/features.csv. Use CPython 3.11 and the replay packages for that step. Compare the resulting numerical values against the packaged features, allowing platform variation.

```sh
python -B -m triage.encode models folder/queries.zip folder
python -B -m triage.catalog_features folder
```

The additional files before.csv and after.csv use the 114-word text in code/triage/notice.md. To reproduce the positions locally, run `python -B -m triage.notice folder` on the input archive above. Encode both folders using the preceding command with folder/before and folder/after in place of folder. Give `triage.catalog_features` the corresponding directory and second argument before.csv or after.csv. No upstream prompts are shipped.

The post hoc graph control in code/triage/graph.md uses the declared foreign keys and a separate expanded adjacency, as listed in expected/results/graph/pairs.csv. It enumerates every subset of each small catalog. A connected-set ranking with an impossible cardinality gets no credit. With no cardinality constraint the rule admits the empty set. The diagnostic at the correct cardinality is separate from the thresholded selectors. The control tests a connectivity constraint only. None of these scores is a published method's result.

The DuckDB plan check in code/triage/plans.py uses the typed practice tables from the v5.0 controller. It issues EXPLAIN on only the 400 fixed full reference queries and their reduced variants, with no keys registered on these tables. It extracts the distinct table names from the physical plans. These depend on the engine, data and configuration. They do not measure runtime reads, latencies or optimality.

## Which comparisons depend on labels?

The four fixed retrieval methods in code/masked/rank.md score one table at a time. We round at 12 decimal places to break ties deterministically. Each schema retains at most the stated number of tables. All rows of expected/results/ranking/selection.csv cover just the two editions, four rankers and three budgets. The capacity field uses the three earlier finite products in code/results/universe/joint-options.csv. Its unit is a database, giving the best fixed answer per equivalence class of displayed records. It is an in-sample lookup ceiling with exhaustive knowledge of the study panel. The equally weighted programs in the ranking study give equal weight to their phrasings internally. Positions, versions, budgets, interfaces and systems are repeated observations.

The design of the incomplete-label exercise is recorded in code/triage/missing.md and missing-addendum.md. The supplied neighbor archive contains a complete reference answer and one flip per schema table in a separate artificial product. The full labels are visible to this simulation, hidden only from the policy ordering the inspections. The original choice of the artificial generator is informed by the benchmark. The proof bounds are conditional on the lower and upper sets, the shared-program assumption and the proposed system outputs. They do not measure confidence from sampling.

For the strict interface, read code/masked/strict.md. Every batch where a file was removed requested a forbidden file on the first run. Each such batch therefore already failed the four-run criterion. The files in code/results/strict associate each termination with a missing table, a set of requests, a reader and a set of visible files. Full-schema results use the existing replies. Operational programs under audit are for inspection, outside scoring.

## Rebuilding published mention indicators

The offline check starts from derived table sets per question. To reconstruct them without original annotations in this archive, obtain the Spider parquet as described in original/README.md and two further files under their providers' terms. From [Lei et al.](https://aclanthology.org/2020.emnlp-main.564/), take [spider_ant_train.json](https://github.com/DejianYang/slsql/blob/main/data/spider_ant_train.json). From the [LEVER release](https://github.com/niansong1996/lever), take the [verification data archive](https://drive.google.com/file/d/1pxFSnQVZKTJ9uAeZWiMopMbP8pdWK7GI/view). Code/nativejoins/links.py checks all three digests. Under a local folder named SOURCE, use nativejoins/train.parquet, linkage/spider_ant_train.json and grounding/lever.zip. From the study folder with DuckDB 2.0.1 installed run the following, setting SOURCE to the absolute root.

```sh
cd code
python -B -m nativejoins.links "$SOURCE" results/nativejoins/catalog.csv /tmp/reconstructed_mentions
cmp results/mentions/mentions.csv /tmp/reconstructed_mentions/mentions.csv
```

Exact database, question and SQL identify the LEVER metadata. Never align this archive by position. The annotations are indexed by the original 7,000 training row positions. Only two rows in the selected fragment have different token counts, retained in the primary table-level analysis and removed in a separate check. No individual span matching is inferred. The reported links are SQL-conditioned and say nothing about annotator assessment of TabTS.

## How robust is a ranking?

Use the standard-library functions in code/triage/interval.py on a list of pairs of proposed sets, the known mandatory set and a sufficient upper set. For one program the pairs can be from several wordings. Leave an unverified table in the upper set. A negative result in an intervention experiment is not a proof of dispensability. The two endpoints use the same target on both sides of the comparison. They may require different completions from one another. In particular, two selectors making identical mistakes have a zero gap even when their individual scores are uncertain.

```python
from triage.interval import extremes
pairs = [({"fact","time"},{"fact","directory"})]
print(extremes(pairs, {"fact","time"}, {"fact","time","directory"}))
```

Run the example inside code/. It returns the exact interval [0, 1/2]. The zero endpoint arises when both proposals omit one table. Excluding the directory by a sufficient computation gives a singleton interval [1/2, 1/2]. Signed gaps are aggregated over programs, with equal weight inside each program.

The stability file under expected/results/ranking/ reports the minimum number of program, operation or source groups that must change to erase a strict order. It allows alternative table lists, even implausible ones, while keeping predictions fixed. The challenged column gives the remaining signed gap in the most adverse re-interpretation of four specific programs identified in the model-language checks. The oracle file computes an optimal order for disclosing full labels with information about the true gains. This lower limit is retrospective. See code/masked/stability.md.

## Two real racing releases

Run `python -B mixed.py` here for an offline check on counts and counterfactual flags. For a full source replay use `python -uB mixed.py --inputs /path/to/private`. All six files must match vintage/sources.csv. The earlier directory is formula_1.sqlite in the root of that private folder. Extract it from the [BIRD Mini-Dev archive](https://bird-bench.oss-cn-beijing.aliyuncs.com/minidev.zip). Place the later five parquet files in rel-f1/db/db/ under that same private folder. They come from [RelBench v1.1.0's data registry](https://github.com/stanford-star/relbench/blob/v1.1.0/relbench/datasets/hashes.json), entry rel-f1/db.zip, SHA-256 ec31a4e1bc2b2f9c36c05fcd3dfe2a40a506f335dc51ce79c3ec8bb40feb1482. The published archive location is [rel-f1/db.zip](https://relbench.stanford.edu/download/rel-f1/db.zip). Later releases can have different formats. The archive is not included. Use the versions specified here under applicable source conditions. The check uses a fresh directory and both CSV ledgers. It includes all 58 settings of 67 questions, even when the directory supplies visible fields. For the primary contrast filter to mode aligned and extra 1, the directory the complete-data reduction can omit. The operation compares joining earlier membership against later displays on a constructed mixture. It does not assert that those files were ever issued together.

The file expected/results/ranking/attribution.csv holds the full cross-tabulation for each system pair. W, L and T denote a win, loss and tie for the first system. The first character refers to the initial score and the second to the score against the least set. The nine counts are unweighted question counts. The other columns use equal program weights. Broken gives the contribution from initial ties, erased from new ties, flipped from reversals on individual tasks and magnitude from the remainder. The four terms sum to final minus initial. The same candidate selections are used at each comparison.
