# Independent reports from RDL-Bench 2.0

This is a diagnostic on reference computations. It does not evaluate the RDL-Bench official answering track. See the population and decision records in rdl/protocol.md, execution.md, rotation.md and scoring.md. The latter two are follow-ups. Checksums are local records of file content, not independent time stamps.

## Verification

With unoptimized CPython 3.11.15, run the first command from this directory. It uses the standard library to reconstruct all lower sets, rankings, retrieval metrics and common-target intervals from the indicators and feature scores. It verifies both aggregate and question-level results. With the optional libraries in requirements.txt and 1.5 GB of temporary space, the second command repeats all database executions from the [upstream archive](https://github.com/cy623/RDL-Bench/releases/download/v2.0/rdl-bench-v2.0.zip). Use the exact 239091668-byte file with SHA-256 25e048c6da8b04997b93a9cd16f0e7431b5289caf44dcd998e133e6f1a6f97cd. It reads only the manifest and the fixed parts of the three domains. No code is run from the upstream release.

```sh
python -uB replay.py
python -uB replay.py --archive /path/to/rdl-bench-v2.0.zip
```

The two checks share the archived scores. To repeat model inference, prepare the models with the exact revisions and files in triage/download.py and triage/weights.sha256.txt. Downloading is optional, requires a network connection and is never invoked by replay.py. For encoding we used torch 2.8.0 with transformers 4.57.6 and NumPy 1.26.4 on CPU. Floating-point inference can differ on another machine. Use paths outside the release tree.

```sh
python -B -m rdl.source /path/to/rdl-bench-v2.0.zip /scratch/inputs
python -B -m triage.download /scratch/weights
HF_HUB_OFFLINE=1 python -B -m rdl.embed /scratch/weights /scratch/inputs
python -B -m rdl.features /scratch/inputs /scratch/inputs
```

Compare /scratch/inputs/features.csv with results/rdl/features.csv by (db, id, table). Use an empty scratch directory. Features hold BM25, BGE-small-en-v1.5, E5-small-v2 and the MS MARCO MiniLM-L6-v2 cross-encoder for names only. The description control applies to the first three. Quantization is not used. Ties after rounding scores at twelve decimals use the same hash as the TabTS selectors. Short hash inputs are only deterministic orderings. No representative sample or significance inference is intended.

## Files

For each domain the panel and rotate files have one row per attempted edit. The keys and edges counters test the key and link assumptions. The file base.csv compares row counts only where reported unambiguously. A row of SQL nulls is distinct from an empty answer. Status codes count skipped edits when the base was unstable. A witness requires two orders of both results. In lower.csv, named is the upper set, each other set contains only positive evidence. The either column combines both edit families, and safe_both additionally excludes deletions that may strand a key. See evidence.csv and status.csv for totals. The clean flag excludes any database with pre-existing missing matches.

The named file scores every system and request against the supplied SQL table names. In methods and contrasts, named uses all these tables. Low and high use every compatible completion of the indicated lower set. Against gives the subtracted method. A self comparison uses primary minus the mean of the three variants. Fixed cardinality, covering, exact selection and answer quality are different outcomes. A known subgroup is defined by the witnesses, never by retrieval. Distinct SQL groups in this cohort each comprise one question with four wordings. The all group is the unfiltered question average. Each domain is reported separately. The oracle budget is a diagnostic that knows how many tables are in each candidate target. Do not supply this information in a fixed-budget study.

## Attribution

Yao Cheng and Siqiang Luo, [RDL-Bench](https://arxiv.org/abs/2610.21382), [release v2.0](https://github.com/cy623/RDL-Bench/releases/tag/v2.0). See their [licence](https://github.com/cy623/RDL-Bench/blob/main/LICENSE.md) and [source notes](https://github.com/cy623/RDL-Bench/blob/main/DATA_SOURCES.md). The publisher identifies CC BY-SA 4.0 for its annotations except CC BY-NC-SA 4.0 for Olist. Via the CTU Prague repository, the snapshots derive from Olist's Brazilian e-commerce data (CC BY-NC-SA 4.0), Cross Validated on Stack Exchange (CC BY-SA 2.5 or 3.0) and the U.S. Bureau of Transportation Statistics (government data). This study generates retrieval scores and new intervention statistics. No source questions, reference SQL text, database rows, edited records or answers are included. Obtain the archive separately under its publisher's conditions. Limit use to research and do not identify individuals.
