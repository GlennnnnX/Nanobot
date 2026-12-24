# Auditing access and creating a private panel

Keep the entire evaluator, the unpacked tree and all logs on the controller. Run the commands from the main extracted folder. The examples assume `python -B check.py --out work` has finished. Use CPython 3.11.15 with DuckDB 2.0.1 for generation. These actions never execute submitted programs. A separate evaluator should freeze the pipeline and sampling plan before choosing seeds.

## Reading a card

There are 400 entries for the base interpretation and two more for each of the 133 requests with competing directory guarantees. Search `tools/cards.jsonl` by `id`. An empty `uncovered` denotes complete coverage. Otherwise it names the directory allowed to omit an entry. Each card includes the request and interpretation, groups, eligibility, read columns and their uses, explanations for omitted tables and a concrete witness location per included table. The machine-readable schema and original constraints are in `work/5.0/controller`. A two-part witness locator indexes a panel filename and its zero-based point. A three-part one indexes a generated directory intervention by seed, directory and deletion level.

```sh
python -B tools/controller.py work access cards
python -B tools/controller.py work access quick
python -B tools/controller.py work access full
```

The first command derives table sets without consulting IDs, SQL or reference labels, then compares them with the witness index. This is an author-written symbolic control on a closed vocabulary. It knows the design, parses output names and recognizes the seven dashboard predicates. It shares the public computation parser and downstream statistics with the main implementation. The tool is not a test of reader agreement or an independent trained system. It takes the active directory as given. The private policy scorer resolves the policy separately.

The two other commands execute a projected implementation. For each source, a dry run on empty inputs yields a list of typed reads. The caller retains just those tables, extracts the indicated fields in canonical tuple order, and passes only those arrays to the routine deriving observations. Every runtime request for columns has to match the dry run. It then requires identical ordered result rows with the full interpreter, without the numeric grading tolerance. In particular, for q285 and q286 it enumerates qualifying keys and has no access to results. In the three rolling racing cases the list of retained day, team and value triples suffices to apply the existing exact threshold code. No substituted key represents a real driver.

The unit of access remains the whole table. The field list describes a sufficient computation on that canonical sequence. It is neither a column-minimality claim nor a license to change row order. The quick check uses 1,415 base evaluations on seed 11 and 532 policy evaluations at full and 20% loss. Full mode uses 18,860 base evaluations on 78 panels, and 6,384 policy evaluations over two schemas, four seeds and six deletion levels per directory. Repeated data are deliberately retained. Equality on these finite samples supplements the argument about preserved attributes, multiplicities, dates and comparison inputs in the paper. It cannot mechanically establish arbitrary program equivalence.

## Ticketed selection logs

Use the blank logs and validator in the separate 5.0 input kit. Do not expose either scorer to solvers.

```sh
python -B tools/controller.py work selection core core-log.jsonl
python -B tools/controller.py work selection policy policy-log.jsonl
```

Both consume one string-valued `raw` reply per `ticket` and reject missing, duplicate or foreign tickets. Blank responses are invalid and score zero. The core command uses the exact same dispatch and scorer as the original ID-based interface. Policy tickets also work directly with `switch.score` in the staged controller.

## Answer clarification

The shared guide in every newly generated answer packet appends the following sentence group. Use `python -B tools/controller.py work practice q036` for practice with the same guide. The historical dispatcher inside the frozen archive omits these notes.

> For volatility changes, compute the signed difference (late minus early) before rounding. Use its unrounded absolute value for ranking. Round early_volatility, late_volatility and volatility_change separately to four decimal places under the display rule above.
>
> For a per-event yes, no, invited or maybe attendee count, count attendance rows whose status equals that literal word. Count repeated entries. In particular, a no count is the number of explicit no rows. It is zero when there are no rows.

The same check also compares two readings of all ten requests for the no count. Replacing that metric by an indicator of no affirmative entries fails all ten practice answers. Both readings would use the attendance log. This contrast tests a possible misreading, without asserting that any respondent made it.

Run `python -B tools/controller.py work rounding` to check all 20 relevant requests. On the practice snapshot, both raw and separately displayed values pass the existing numerical tolerance. Subtracting the displayed values instead changes 8 of 60 rows and fails 7 of 20 practice answers. Across 846 stored evaluations with repeats this shortcut fails 482 answers, affecting all 20 requests. This is a calculation sensitivity. It is not a count of actual reader errors. The existing 5.0 selection and policy inputs, practice snapshots, answers, and all completed studies remain unchanged.

## Private data for new answer evaluations

Choose a new, empty destination name. Omitting the seed draws a 96-bit value locally. The seed and answer keys are retained in the private directory. To reproduce a run, supply its integer using `--seed` with another unused directory. This creates new database contents for the same specifications and schemas. The selection labels are public. The procedure cannot make old questions secret or remove exposure to row generators.

```sh
python -B tools/controller.py work prepare private
python -B tools/controller.py work issue private TICKET
python -B tools/controller.py work grade private returned.jsonl
```

Use a ticket from `private/blank.jsonl` in place of TICKET. Give only the issued JSON to an isolated solver, with no prior context, environment, routing key or shared database. Never put the solver in this directory. The packets contain actual data arrays and can be large. Use an evaluator-controlled adapter appropriate to the intended system. No internet, uploaded credentials or hidden web service is needed. Preserve the unedited reply string in `raw`. A timed-out call gets the empty string. Copy the blank log to a private output path and fill every record. Do not skip hard or empty-answer cases.

The generator draws two candidate populations independently for every source and checks all table mixtures. A seeded assignment picks one of the two versions per table. Its complement gives a second snapshot. Test all 400 base requests on both, then all 133 policy requests under each of the two direct policies on both. The latter omit the ceiling of one fifth of the exposed directory using the same seeded routine as the paper. Each answer must agree exactly under the full and projected implementations before any test packet can be issued.

The two results for a request under a single condition form one pair. The report separates 400 base pairs from 266 policy pairs, for 1,332 calls. It reports mean per-call accuracy, both correct, operation-weighted both correct, and the both-correct rate among pairs with a certified answer conflict. Varying the seed changes the number of conflicts. There is no selection for such a conflict. A complement moves many tables and is not itself a one-table lower-bound witness. The additional answer interface is for new evaluations. Do not merge it with earlier model runs.
