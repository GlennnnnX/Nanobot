# Independent rebuild from local source archives

This optional check regenerates the input screens, SQLite interventions, original-join controls, role labels, contrasts and the exact solver messages for the external diagnostic. There are no model weights, SQL sources, external records or questions in this package. It does not fit the table selector or run a model. The study package separately replays archived proposals and scores.

Obtain the following versions directly under their source terms. Do not substitute a later BIRD question set. Preserve this layout under a local input directory.

- In `ibm/`, use the archived prediction files for spider_dev and bird_mini_dev_sqlite from [Text-to-SQL Evaluation Toolkit](https://huggingface.co/datasets/text2sql-eval-toolkit/text2sql-eval-results/tree/39b80c16e8fe2d70fa21b0a816a525acae835650/results). Rename them `spider_dev.json` and `bird.json`.
- In `qt/`, place the original `db-content.zip` from [AmbiQT](https://github.com/testzer0/AmbiQT/tree/2dd908bd4a7173f98fa6637758f4d41852722a5c).
- In `bird/`, place [minidev.zip](https://bird-bench.oss-cn-beijing.aliyuncs.com/minidev.zip), [mini_dev_sqlite-00000-of-00001.json](https://huggingface.co/datasets/birdsql/bird_mini_dev/tree/5b256b5a9c17478f06ed6912612e9a14d17065c8/archive/bird_mini_dev_2025-07-04/data) and the [Arcwise revisions](https://github.com/uiuc-kang-lab/text_to_sql_benchmarks/tree/fe766045c55b6875a43b30e9ac7683df5582f8cf/data) named `arcwise_plat_full_with_diff.json` and `arcwise_plat_sql_only_with_diff.json`.

Use a fresh extraction, CPython 3.11.15 with SQLite 3.53.1 and sqlglot 30.41.0. Run in an isolated offline environment appropriate for evaluating third-party database files and supplied SQL. The script checks input hashes and evaluates queries with an authorizer and resource limits. These checks are not an operating-system sandbox. All changes to source data occur on deserialized in-memory copies.

```sh
python -uB validate.py /path/to/inputs
```

The two SQLite scans check the same query under ordinary and reversed unordered scans. Errors and rejected queries stay in the inventory. The alternative-reference channel requires exact matches on question, schema identifier and evidence. Reference programs receive their own labels. The seven files in expected.sha256 cover the question inventory, FK declarations, omission and preservation tests, three-role cohorts, original join tests and archived program comparisons. Each digest covers the header followed by sorted CSV lines. Printed progress and generated intermediate files remain in the extraction. This rebuild verifies content, including multiplicity. It is sensitive to SQLite version, resource bounds and the exact input bytes.

A complete run ends with 1,163 question–mapping records on 34 relationships and 5,181 distinct prompts checked against their collection-time digest before any generative scoring. New masks or references can give different results. The public question samples are conditioned on stability and on observed responses to interventions.
