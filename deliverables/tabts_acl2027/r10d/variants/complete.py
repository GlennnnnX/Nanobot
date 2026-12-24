"""Full follow-up with all same-name controls. No source records in the output."""
from collections import defaultdict
from .bounds import read
from .census import items, supports, write, FILES
from .panel import copy_of, experiment

def main():
    tasks = defaultdict(dict)
    for row, queries in sorted(items(), key=lambda x: x[0]["id"]):
        if row["group"] == "rejected" or row["distinct"] == 1:
            continue
        db = row["db"]
        if FILES[db + ".sqlite"]["size"] <= 512 << 20:
            tasks[db].setdefault(row["question_set"], (row, queries, supports(queries)))
    rows = []
    for name, groups in sorted(tasks.items()):
        print(name, len(groups), flush=True)
        with copy_of(name) as db:
            rows.extend(experiment(db, list(groups.values()), compare=True))
    write("complete", rows)
    subset = [v for v in read("deletions") if v["group"] != "rejected"]
    keys = {v["id"] for v in subset}
    actual = [{k:r[k] for k in subset[0]} for r in read("complete") if r["id"] in keys]
    assert subset == actual
    print("Initial and expanded screens agree on", len(keys), "groups")

if __name__ == "__main__":
    main()
