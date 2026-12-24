# TabTS · directory coverage

This is a local controller and evidence package. One evaluation request contains an English analysis request, schema, common rules, eligibility rule, guide and one export policy. Select the least set of whole input relations that suffices for the specified answer function under those rules. Data, reference code, keys and routing stay on the controller. All information required to solve a packet is in the packet. A solver may return any ordering of a set, including the empty set, or abstain. See `semantics.md` for the function and the two parts of the proof. Neither the labels nor the answer scorer assess a solver's private reasoning.

Each edition contains 133 underlying requests. Twelve cards per request yield 1,596 selection trials. The two direct documents swap the coverage guarantees. Two further documents reverse sentence order. Eight dated documents implement two independently varied profiles and two choices of their date assignment. An export exactly on the boundary uses the later rule. The date governs the whole export. Keep the profiles that agree. They are important controls. The 200 document-only probes in the separate model analysis measure just the identity of the directory with no inclusion guarantee.

## Editions

Edition 4.6 is the frozen evaluation wording. Its schema uses INTEGER and DOUBLE. The implemented interpreter uses signed 32-bit integers and finite binary64 values. These widths were implicit in the old cards. Edition 4.7 makes them explicit, updates the common conventions, shortens the computation prompt and clarifies eligibility counts. Policy dates and texts, underlying specifications, references and label files remain fixed. Each packet gets an edition-specific ticket. Results from different wordings must be labeled separately.

## Minimal run

Use unoptimized CPython 3.11.15. Start in the folder containing `switch`, `results` and `output`. No environment variables, databases or network services are required for selection and grading. For the optional full evidence check install DuckDB 2.0.1 in this Python environment. File contents are checked with SHA-256. On macOS the first line checks the outer manifest after extraction.

```sh
shasum -a 256 -c SHA256SUMS
python -B -m switch.score check
python -B -m switch.edition 4.7 messages.jsonl
python -B -m switch.score 4.7 replies.jsonl > scores.json
```

Each line of `messages.jsonl` has a controller-side `ticket` and an object called `packet`. Send only one packet into a fresh independent context, never the ticket, other packets, ordering, response history, source archives or this directory. Write each reply verbatim to a new line of `replies.jsonl` as a JSON object with exactly two string fields `ticket` and `raw`. Save an empty string for a missing response. Use the entire response, including any markdown or extra text. Use the same edition for both commands. Replace the example ticket below with a real one.

```json
{"ticket":"example","raw":"[\"races\",\"results\"]"}
```

A submitted array contains distinct table names with exact spelling. All other replies except literal JSON null (abstention) are invalid. Abstention and invalidity count as failure. Extra, repeated or missing log records invalidate the file. For reproducible research retain the controller log and the prompt version. The published tests are inspectable. This is an open diagnostic. The issuer must ensure isolation and disclose any tuning or earlier exposure. The script does not offer a hidden leaderboard.

## Reading the score

Use group `all` and unit `id` first. Each underlying request gets one vote. `direct` requires both direct choices correct, `reverse` both reversed, `opposed` all four dated choices with different profiles, `cube` all eight dated choices, `all` all twelve. The corresponding `*_exact` fields are marginal accuracy. Unqualified `exact`, `valid`, `invalid`, `abstain`, coverage of all required tables (`cover`), any extra table (`extra`), any missing table (`omit`), and number returned (`cost`) are averaged across the twelve trials. A failed response supplies no tables. `all_covered` requires coverage on every trial.

Each one-bit comparison requires two valid outputs. `active` and `inactive` compare the four edges each that edit a guarantee in the applicable or inapplicable profile. `route` compares the two date assignments with opposed profiles. `same_order` compares the two pairs with reversed sentence order. Each checks whether the selection changes exactly when the target changes. An added `_hit` requires both endpoint sets to be correct. Always inspect this stricter measure. The other aggregation units take equal means across operations, SQL groups, five-snapshot answer profiles or sources after averaging within the unit. Treat dates, profiles, settings, repetitions and grouped observations as dependent.

## Rebuilding evidence

```sh
python -uB switch/reproduce.py
```

The command creates a fresh temporary working directory, extracts the pinned 4.6 controller, generates the omissions, performs both SQL and record evaluations and attempts to reconstruct every certificate. It checks the outputs against the supplied bytes. The final audit repeats canonical full-record evaluation on 18,860 original and 6,384 additional request–state entries, including duplicates. One isolated witness for each input plus the sufficiency argument in `semantics.md` establishes minimality for the operational function on its stated domain. See `protocol.md` for what was fixed before observing the new outcomes. A one-row example is a possibility claim.

## Optional mixed-release test

Obtain the BIRD Mini-Dev formula_1.sqlite and RelBench rel-f1 Parquet files from their original sources under their respective terms. The runner verifies the exact earlier database hash in `vintages.py` and the five later file hashes in `f1hashes.csv`. Supply the directory that directly contains those five files. The package contains no source rows or entity crosswalk. The replay reads copies in a temporary directory and never modifies either input.

```sh
python -uB switch/reproduce.py --bird /path/to/formula_1.sqlite --racing /path/to/rel-f1/db/db
```

This checks `releases.csv` and `mixed.csv` independently. In the latter, use `mode=aligned` and `extra=1` for the primary 67 comparisons. The test preserves later display labels, and only directory membership changes. See `archive.md` for the other controls. The later archive has ten qualifying records without a matched result. It lies outside the complete synthetic contract. A real-data replay is separate from the proof. The diagnostic does not estimate how often people combine these releases.

Keep this research copy within the authorized review context. No rights in third-party data, releases or model weights are granted.
