# Source and component register

Anonymous review copy. Release status is separate from auditability. The benchmark uses newly generated measurements, identifiers and directory entries. The benchmark and the tests on other people's published inputs are separate parts of this study.

## Who needs which material?

| Component | Contents in this copy | Distribution boundary |
| --- | --- | --- |
| Selection inputs | Authored reports, a shared guide, policies, schema contracts and formatting code | Can be extracted alone by the evaluator. No original source records, answer labels or pretrained parameters needed. |
| Evaluation software | Controller programs, grader, proof checks, fixtures and record generators | Newly written code. The proposed public terms for author-owned software are MIT. Final copyright statements belong in the de-anonymized release. |
| Original documentation and data | Authored benchmark text, interpretations, tests, generated worlds and derived outputs | The proposed public terms for author-owned task text, contracts and documentation are CC BY 4.0. Generated records, model replies and third-party derivatives require separate review. |
| Empirical logs | Archived predictions, model-assisted reviews, scores, counters and code for recalculation | Keep away from solvers. A response is not a human judgment. No right to distribute a provider's model or data follows from a logged prediction. |
| Upstream checks | Reference identities, digests, structural indicators and intervention effects | Obtain upstream inputs separately. No source database, question corpus, predictions archive or pretrained weights from those providers is bundled. |

These proposed terms do not license this copy. The named publishers govern their respective materials. The source links and revision records below help assess and rebuild the experiments. Check the applicable terms for the exact version and intended use, including any database-specific restrictions. An upstream project's software license alone cannot authorize redistribution of the underlying records. Use only authorized copies in a private workspace.

## Origins of the six schemas

| Source or publisher | Source information | Use here |
| --- | --- | --- |
| Microsoft, [Predictive Maintenance](https://github.com/microsoft/SQL-Server-R-Services-Samples/tree/master/PredictiveMaintenance) | [Repository license](https://github.com/microsoft/SQL-Server-R-Services-Samples/blob/master/LICENSE) identifies CC BY 4.0 | A schema for readings and incident logs. Measurements are simulated. |
| Miller et al., [Building Data Genome 2](https://doi.org/10.1038/s41597-020-00712-x) | [Project notice](https://github.com/buds-lab/building-data-genome-project-2/blob/master/LICENSE) identifies attribution and share-alike 4.0 | Synthetic hourly weather and meter tables, building profiles and key constraints. |
| [RelBench](https://huggingface.co/datasets/stanford-star/relbench-v1), rel-event | Registry flags Kaggle competition-only use and no redistribution of its records | The released generator samples synthetic events, city codes, responses and interest flags. No event record or export is required for this benchmark. |
| RelBench, rel-hm | Registry flags a noncommercial academic restriction and no redistribution of competition records | The generator produces its own products, categories, customers, price values and dates. No raw shopping history. |
| RelBench, rel-f1 | Registry lists CC BY-NC-SA 3.0 for Ergast database images | Core races and drivers are simulated. A separate local-only check uses [v1.1.0 archive hashes](https://github.com/stanford-star/relbench/blob/v1.1.0/relbench/datasets/hashes.json) and an older BIRD directory. See study/vintage/sources.csv and study/README.md. |
| RelBench, rel-stack | Registry lists Stack Exchange CC BY-SA 4.0, with earlier posts under 2.5 or 3.0 | Only synthetic post IDs, dates, scores and relationships. No post text needed. |

The registry describes its own datasets. It does not authenticate every earlier snapshot. The core generators implement simplified and changed schemas with new columns, values and data conventions. These are controlled situations and may be implausible. Historical source-based development does not turn the synthetic collection into a sample of real requests. Do not include source archives in a public fork of the core.

## External interpretation and retrieval checks

| Evidence | Publisher and terms information | Where to check inputs and transformations |
| --- | --- | --- |
| Spider | Yu et al., [Spider](https://yale-lily.github.io/spider) and [dataset card](https://huggingface.co/datasets/xlangai/spider), CC BY-SA 4.0. [AmbiQT](https://github.com/testzer0/AmbiQT) provides a database mirror. | original/README.md pins the parquet and archive. original/indicators holds the selection record. The SQL and text are not supplied. The mirror grants no additional rights here. |
| SLSQL schema links | Lei et al., [EMNLP 2020](https://aclanthology.org/2020.emnlp-main.564/) and [annotations](https://github.com/DejianYang/slsql). The [LEVER](https://proceedings.mlr.press/v202/ni23b.html) release supplies metadata. | study/code/nativejoins/links.py verifies the exact three input digests. The study records derived table-level flags. No license for redistributing either original archive is asserted. |
| BIRD | Li et al., [development](https://huggingface.co/datasets/birdsql/bird_sql_dev_20251106), [filtered training](https://huggingface.co/datasets/birdsql/bird23-train-filtered) and [Mini-Dev](https://huggingface.co/datasets/birdsql/bird_mini_dev) cards identify CC BY-SA 4.0. Third-party databases may have additional terms. | original/README.md gives revisions, local file names, database mirror and size exclusions. Calendar windows and file interventions are new. |
| Separate reporting rule | [Text-to-SQL Evaluation Toolkit](https://huggingface.co/datasets/text2sql-eval-toolkit/text2sql-eval-results) indicates CC BY-SA 4.0 for its results. [Arcwise revisions](https://github.com/uiuc-kang-lab/text_to_sql_benchmarks) are referenced separately. | external/README.md pins the prediction archive, SQLite files and revisions. Use the specified upstream terms. Only the added retrieval and decision exercise is evaluated. |
| Multiple interpretations | Xu et al., [SpecBridge](https://github.com/Xyc-arch/specbridge-artifact), CC BY-SA 4.0. Hu et al., [ARCS](https://huggingface.co/datasets/megagonlabs/arcs), CC BY 4.0. | readings/README.md and readings/variants/files.json give commits and per-file checks. The comparison groups SQL readings and changes tables in local copies. |
| Reports from other authors | Cheng and Luo, [RDL-Bench v2.0](https://github.com/cy623/RDL-Bench/releases/tag/v2.0). The [annotations](https://github.com/cy623/RDL-Bench/blob/main/LICENSE.md) are CC BY-SA 4.0 with CC BY-NC-SA 4.0 for Olist. The underlying data retain separate conditions. | reports/README.md gives the digest, domains, attribution, derived outputs and rebuild procedure. The study uses edits, reorders and retrieval scores. No predictive tasks. |

## Models and frameworks

| Material | Provider information | Included evidence |
| --- | --- | --- |
| [BGE](https://huggingface.co/BAAI/bge-small-en-v1.5), [E5](https://huggingface.co/intfloat/e5-small-v2) and [MS MARCO MiniLM](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2) | Model cards list MIT, MIT and Apache 2.0, respectively. | Revision and file digests in reports/triage/download.py and weights.sha256.txt. Stored predictions and derived representations only. |
| [Qwen3-4B GGUF](https://huggingface.co/Qwen/Qwen3-4B-GGUF) and [Phi-4-mini-instruct](https://huggingface.co/microsoft/Phi-4-mini-instruct) | Original cards identify Apache 2.0 and MIT. The Phi experiment used the [bartowski quantization](https://huggingface.co/bartowski/microsoft_Phi-4-mini-instruct-GGUF). | study/audit/local4/README.md and study/code/triage/replication.md describe local generation. Archived responses include failures. |
| [Nanobot](https://github.com/HKUDS/nanobot) | MIT. See NANOBOT-LICENSE.txt. | Generation framework used for local runs. No model or running server is needed for offline summaries. |
| Service models | Identifiers in the study records describe sessions and cannot assure a particular weight checksum. | AI-assisted reviews and program development. No provider software, credentials, account identifiers or endpoint access supplied. |

No external respondent took part in this artifact's internal model reviews. Independent upstream annotations were made for their source tasks. Do not represent them as human approval of these reports, edits, answers or judgments.
