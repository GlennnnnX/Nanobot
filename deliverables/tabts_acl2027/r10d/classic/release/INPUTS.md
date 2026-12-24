# TabTS 5.0 selection inputs

This small kit has **no labels, answers, request IDs, SQL, support explanations or source rows**. It is a local development copy. Confirm rights before redistribution.

Each line of `core.jsonl` or `policy.jsonl` is a complete task. There are 400 and 1,596 lines respectively. The second file repeats 133 requests in twelve settings. The files are ordered by hash. The policy questions overlap with the core. Do not give a solver this directory, the other packets, the evaluator copy, earlier conversations, cached answers, labels or identifiers. Start an isolated call for every line. Pass the corresponding value in `system.json` as the system message. Use only the line as the user message. For the exact Python rendering used in the local experiments, parse the line and serialize with `json.dumps(packet, ensure_ascii=False, separators=(",",":"), allow_nan=False)`.

Save a private line for every call. Use `wire.ticket(packet)` and the exact returned string. Ticket creation uses ASCII-escaped JSON in the original key order. Keep the ticket away from the solver. A timeout or missing model reply has the empty string as its raw response. Do not repair a malformed answer. A JSON null means abstention. The empty array is an actual zero-table prediction.

Use CPython 3.11 in the extracted directory. The following example emits a complete blank response log, then checks the format. Replace core by policy to test the second file.

```sh
python -B wire.py core > blank.jsonl
python -B wire.py core --check blank.jsonl
```

The blank log should contain 400 invalid replies. A log with duplicate, unknown or missing tickets is rejected. The checker knows the schema, so it can check whether each response is an array of distinct allowed names. It has no way to tell whether a prediction suffices. Keep the two raw logs separate and pass them to an evaluator. The private scoring commands are in the evaluator README. Use the separate fresh-data interface for computing answer rows.
