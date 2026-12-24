# TabTS 5.0 · data and evidence

**Keep this copy with the evaluator.** Extract both archives to the same directory. START.md and inputs/README.md describe the software and how to send one selection packet at a time.

| Path | What it measures | Unit and boundary |
| --- | --- | --- |
| inputs/core.jsonl | Smallest sufficient set given complete coverage | 400 constructed English reports on six schemas. No records shown. |
| inputs/policy.jsonl | Reading eligibility and export rules | 133 of the 400 reports, each shown under 12 documents. Two schemas. |
| evaluator/ | Set and keyed answer scoring, constructive arguments and one-table witnesses | 400 base cases and 266 direct coverage cases. The added dated documents select existing rules. |
| study/ | Archived responses, learned selectors, sensitivity checks and blind AI critiques | Scores retain failures. The labels were shared between 4.6 and 5.0. Wording and reader results are edition-specific. |
| original/ | Source reconstruction and interpretation audit | Start with 7,000 Spider training rows, 1,534 BIRD development and 6,601 filtered training rows. No source questions, SQL or databases included. |
| reports/ | Independent temporal questions | RDL-Bench 2.0, three databases and four wordings per question. Only derived indicators and model scores. See reports/README.md for the release URI, file digest and checks. |
| readings/ | Published alternative interpretations | Original SpecBridge and ARCS requests with distinct SQL readings. The executed subset uses independent file edits. See readings/README.md for domain and exclusion tables. |
| external/ | Separate reporting rules for eligible program–directory pairs | Optional reconstruction using previously published Spider and BIRD materials. |

The 400 core reports use 30 operations. They descend from a development pool once screened by model outcomes. Of 393 retained specifications, 245 had been selected and 148 had been omitted. Seven are replacements. Repeated formulas, equivalent outputs, reused documents and generated data are all material to interpretation. The selected programs in original/ have explicit complete and relaxed coverage assumptions. Their SQL interpretations can disagree with the question. Some inputs in all tracks are implausible as records about real entities. No personal conclusions should be drawn from edits, generated names or placeholder values.

## Source and use notes

See SOURCES.md for the source register, per-component boundaries, attribution and the checks for each optional reconstruction. The record generators use task schemas informed by [Microsoft predictive maintenance](https://github.com/microsoft/SQL-Server-R-Services-Samples), [Building Data Genome 2](https://doi.org/10.1038/s41597-020-00712-x) and [RelBench](https://relbench.stanford.edu/). The latter covers events, racing, fashion transactions and forum records. The core files contain synthetic records. Source comparisons use derived statistics. Neither this archive nor the software supplies the original snapshots. Pinned upstream releases and the required paths are in original/README.md, external/README.md and readings/README.md. Obtain sources directly under the applicable terms.

Reader software and weights are not redistributed. See study/audit/local4/README.md and study/code/triage/replication.md for the [Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B-GGUF) and [Phi-4-mini-instruct](https://huggingface.co/microsoft/Phi-4-mini-instruct) runs. The separate AI reading and implementation reviews use the service model name associated with those sessions. All ratings and annotations from those reviews are machine outputs. They are not surveys of people.

This is an anonymous research review copy. No new license to third-party data, software, model weights or generated outputs is granted. New questions, reference programs, grading software, generated records and execution logs are separate materials. A downstream release license has not been assigned in this copy. The authors must confirm use and redistribution rights before releasing them.
