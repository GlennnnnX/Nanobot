# TabTS 5.0 · review guide

Extract **both** ZIPs to one empty directory. Keep the directory private. It contains solutions. The two archives share subdirectories, with no shared file paths. The data archive contains the question packets, synthetic records, outcomes, indicators and manifests. The software archive includes the checkers and the fixed controller programs with their built-in test fixtures.

## Separate the participant inputs first

A private evaluator needs both archives. A participant needs only the following smaller ZIP. Run this from the joined directory with CPython 3.11 and use a new filename.

```sh
python -B check_release.py --participant ../participant.zip
```

The command checks the exact six permitted files, input digests, packet fields and counts. It excludes all other files even when placed beside the inputs. The participant kit contains 400 core requests, 1,596 documentation packets, fixed system strings and a reply-format checker. Keep the full archives and all released responses away from the solver. Send only one packet at a time. This separation prevents accidental label access in a fresh controlled run. It cannot make a previously published question secret.

## Find the evidence

| Question | Where to start |
| --- | --- |
| Which table is necessary, and can a reader check the example without executing code? | witnesses.html and evaluator/tools/cards.jsonl |
| Does the reference program justify omitting the others? | evaluator/tools/SLICES.md and the full checks below |
| Which systems change order when the target changes? | study/README.md and study/expected/results/ranking/ |
| Where are the upstream versions, checksums, inclusion decisions and rebuild commands? | original/README.md for Spider and BIRD, readings/README.md for multiple interpretations, reports/README.md for RDL-Bench |
| Which terms and restrictions apply to each source? | SOURCES.md, DATA.md and the original publishers linked there |
| How can I rerun the racing release comparison? | study/mixed.py and study/vintage/sources.csv |
| What was independently judged? | DATA.md and the named evidence sources. The TabTS language reviews here are machine reviews. |
| How do I aggregate the supplied predictions without a model or download? | study/replay.py and reports/replay.py |

## Inspect one example

Open witnesses.html locally. Search for q075. Switch between the two incomplete directories. Compare the table set and follow the added directory to its example. Each required table has a pair of databases with incompatible accepted answers. Read the constructive argument alongside the example in evaluator/tools/cards.jsonl. The certificate is for the stated reading of the report.

## Check the installation

Use unoptimized CPython 3.11.15. The first command below uses only its standard library. No network, model inference, credentials or new software installation is required for that check.

```sh
python -B check_release.py
```

Run the first command below once to create the private working directory. Both controller checks use that directory. The study and original checks can run independently. Consult requirements.txt and README.md inside each area before running. The extended checks depend on the stated versions. The reference environment used SQLite 3.53.1. Original data from other benchmarks are optional and must be obtained separately for source rebuilds. No script in these commands runs a solver's submitted program.

```sh
python -uB evaluator/check.py --out private
python -B evaluator/tools/controller.py private access quick
python -B evaluator/tools/controller.py private rounding
python -uB study/replay.py
python -uB original/validate.py
python -uB readings/replay.py
python -uB reports/replay.py
```

For full verification use a new destination with the evaluator's `--full` option and select `access full`. Run `study/replay.py --full` to include repeated fits. The optional `original/validate.py` and `external/validate.py` checks with a local directory of upstream archives have different input layouts and purposes. The first deals with the existing Spider training questions and programs, plus the BIRD calendar analysis in its separate --bird mode. The second rebuilds a separate reporting-rule experiment using other sources. An independent check of published alternative readings uses `readings/replay.py --inputs` with the flat directory in readings/README.md. See DATA.md.

## Evaluate a new system

1. Read inputs/README.md. Use **one** packet at a time with no identifiers, answer access, persistent chat history or feedback. For selection send only the system string and packet. Keep a raw reply log privately, including empty entries for failures.
2. Grade the log with the procedure in evaluator/tools/ACCESS.md. A correct answer to the report and a correct decision about which tables suffice are different endpoints.
3. For a fresh test of final answers, freeze the solver first. Use the private preparation, issue and scoring commands in ACCESS.md. A new seed changes the rows, with the same underlying request. The released prompts and schema are public to the experimenter. This does not create a secret set of new questions.

The reviewer and study folders include text used in previous experiments, such as task instructions and unedited responses. These are recorded data. Keep them outside all solver contexts.
