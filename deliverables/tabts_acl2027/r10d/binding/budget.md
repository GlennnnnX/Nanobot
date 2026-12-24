# Four more requests per table

This follow-up was specified before neural predictions on either set of edited WikiSQL question pairs. We had seen the lexical control, input counts, TAPAS rank limits and TAPEX training timings. The comparison is internal. The questions and tables are public and the original readers have trained on related data. No held-out user study is implied.

A compositional test has more opportunities to expose errors. Does testing the combination add coverage beyond spending the same number of requests on another example of a single change? Use all source pairs with a second spare row whose displayed value is different from the original two and the first donor. These are 1,157 test and 595 development tables. Select by minimum SHA256 of the serialized list ["budget",107,uid,row]. Resolve hash ties by source index. Change no other feature. Reuse both original answers. Run independent passes for both Small checkpoints in the original display condition, adding 12 requests a table, four per check (2 recipients times 2 questions). Retain failures at the embedding limit. Keep the optional generated-text baseline outside this check to limit computation.

For each of the two donors in turn, start with the original pair, both value edits and both pure reorders. If those ten answers are correct, compare the following equal-cost additions.

* The two compositions for that donor, four requests.
* The two value edits for the other donor, four requests.
* The two reorders for the other donor, four requests.

Count detection per starting ten-answer pass, and unconditionally with zero when that gate fails. Show both directions, their average, and how often only the compositions would find a failure even after testing both donors' single changes. Report the mean paired advantage against each addition and a 50/50 mixture of the two single-change additions. Treat the two starting points on one table as a pair of directions with equal weight, not independent events. Ten thousand paired percentile resamples of source tables. Include location-only grading in addition to strict value match. Check the subset without pretraining-split text or table overlap under the recorded filter and without cell or sequence truncation. No claim that this schedule dominates every possible extra test or that a positive difference must occur.

Offer a separate seeded generator for researchers to change the donor. The seeds here are public so none is an evaluation secret. This lock is before computing results for the two Small readers, with the main diagnostic and lexical outcomes known.
