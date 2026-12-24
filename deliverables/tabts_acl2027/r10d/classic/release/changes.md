## Evaluation in v4.6

Use the **raw log** for all scored experiments. Each UTF-8 JSON line has exactly two keys. Use `id` (practice or selection) or `ticket` (panel) for routing. The value of `raw` must be a string containing the unedited wire response. For instance, `{"id":"q001","raw":"[\"telemetry\",\"machines\"]"}` records a table choice. Use `"raw":"null"` for an explicit abstention. Record a missing or empty reply as an empty string, which is invalid. Report failures in the same denominator. Route and save these records on a trusted controller. A solver must never write the log directly.

```sh
python -B -m classic.t4.loggrade selection selection-log.jsonl --statuses selection-status.json
python -B -m classic.t4.loggrade practice practice-log.jsonl
python -B -m classic.t4.loggrade panel panel-log.jsonl --split other --plan fixed
```

The scorer reconstructs one of three mutually exclusive statuses for each request. A well-formed array is submitted, even if empty or wrong. A literal null is an abstention. Otherwise the reply is invalid. Reject duplicate object keys, unknown or repeated table names, non-object answer rows, missing or additional fields, non-scalar or wrongly typed values and duplicate row keys. Numeric fields accept finite JSON numbers of absolute value at most 10⁵⁰. See row-schema.json for exact fields, scalar types and row keys. A wrong number counts as a submitted error. Invalid replies and abstentions both score zero. Their combined count is null_outputs, or the null_rate in aggregated selection metrics. The statuses file is regenerated from raw text. Audit the provenance of the raw logs separately.

Private normalized files are for testing the underlying metric routines. They lose the distinction between a refusal and an invalid reply. The controller can use those routines to exercise the supplied demonstration.

### Interpretation and checks

The recommended table-selection report is the mean exact set across the 30 operation families with coverage and cost, including all 400 requests. Report also the means over 383 SQL groups, 341 five-snapshot answer profiles, 400 ids and six sources. Practice has 339 different reference answers. The groups capture repetition in this collection. Identical outputs alone do not identify equivalent computations.

For contrasting answers, report the **other fixed** plan's separated_question_macro and unchanged_question_macro. Compute each within qualifying questions over the corresponding pairs. Give the number of contributing questions and pairs for each mean. Return null for a mean with no corresponding pairs. The all-pair question_macro combines both types. The complete count requires every pair for a question. Report all denominators. Repeated cases, wordings, sources and families are dependent.

In q351, pre-cutoff monthly values are from completed months strictly before the month containing March 15, 2020. In the practice file, including March in the percentile fit changes the first group from Group5 to Group1. The question was clarified with no change to its computation. The three transaction contrasts with a mid-March split instead use individual dates. The new test uses January through March values 0, 4 and 8. The percentile from January and February is 3. Including March would raise it to 6. Another check covers the lagged constant response. The pinned engine returns 1 for REGR_R2 with a constant response and a varying predictor. The test suite checks both same-month and lagged cases as well as constant predictors. Additional tests cover completely missing weather.
