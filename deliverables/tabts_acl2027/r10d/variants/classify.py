"""Keep forced differences, fully certified invariants and unresolved groups separate."""
from collections import Counter, defaultdict
from .bounds import read, save, bounds

def classify(item, names, rows, mode):
    low = {k: set() for k in names}
    exact = {k: set() for k in names}
    state, bags, precise = "size", "", ""
    observed = set()
    if rows:
        first = rows[0]
        assert first["arm"] == "base"
        state, bags, precise = first["status"], first["rounded"], first["bags"]
        if mode == "no_limit" and any(x["limit"] == "1" for x in rows):
            state = "limited"
        if mode == "clean" and first["base_fk"] != "clean":
            state = first["base_fk"]
        for x in rows:
            if state != "ok" or x["status"] != "ok" or x["arm"] == "base":
                continue
            if mode in ("partial", "clean") and x["arm"] == "all":
                continue
            if mode == "clean" and x["test_fk"] != "clean":
                continue
            t, key = x["table"], x["reading"]
            observed.add((t, x["arm"]))
            if x["changed"] == "1":
                exact[key].add(t)
            if x["separated"] == "1":
                low[key].add(t)
        if state == "ok" and not observed:
            state = "no_edit"
    info = bounds(list(low.values()), list(names.values()))
    valid = state == "ok"
    kind = "undecided"
    if info["changes"]:
        kind = "different"
    elif info["closed"]:
        kind = "same"
    finite = int(len({frozenset(v) for v in exact.values()}) > 1) if valid else ""
    if kind != "undecided":
        assert valid and finite == int(kind == "different")
    return dict(mode=mode, group=item["group"], db=item["db"], id=item["id"],
                name_diff=int(item["varies"]), name_extra=int(item["larger"]), state=state,
                mutations=len(observed), exact_bags=precise, rounded_bags=bags,
                answers_differ=int(valid and int(bags) > 1), kind=kind,
                finite_diff=finite, **info)

def summary(mode, group, db, rows):
    ct = Counter(x["kind"] for x in rows)
    return dict(mode=mode, group=group, db=db, n=len(rows),
                skipped=sum(x["state"] == "size" for x in rows),
                tested=sum(x["state"] == "ok" for x in rows),
                name_diff=sum(x["name_diff"] for x in rows),
                same=ct["same"], different=ct["different"], undecided=ct["undecided"],
                answers=sum(x["answers_differ"] for x in rows),
                answer_same_set=sum(x["answers_differ"] and x["kind"] == "same" for x in rows),
                answer_diff_set=sum(x["answers_differ"] and x["kind"] == "different" for x in rows),
                finite_diff=sum(x["finite_diff"] == 1 for x in rows),
                finite_only=sum(x["finite_diff"] == 1 and x["kind"] == "undecided" for x in rows),
                closed=sum(x["closed"] for x in rows), premium=sum(x["premium"] > 0 for x in rows))

def main():
    names, tests = defaultdict(dict), defaultdict(list)
    for row in read("supports"):
        names[row["id"]][row["reading"]] = set(row["tables"].split("|"))
    for row in read("complete"):
        tests[row["id"]].append(row)
    items = {}
    for x in sorted(read("inventory"), key=lambda x: x["id"]):
        if x["group"] != "rejected" and int(x["distinct"]) >= 2:
            items.setdefault(x["question_set"], x)
    assert {x["id"] for x in items.values() if x["in_budget"] == "1"} == tests.keys()
    results, sums = [], []
    for mode in ("all", "partial", "clean", "no_limit"):
        groups = defaultdict(list)
        for x in items.values():
            row = classify(x, names[x["id"]], tests[x["id"]], mode)
            results.append(row)
            for db in ("overall", x["db"]):
                groups[x["group"], db].append(row)
        for (group, db), rows in sorted(groups.items()):
            block = summary(mode, group, db, rows)
            sums.append(block)
            if db == "overall":
                print(*block.values())
                print(Counter(r["state"] for r in rows))
    save("decisions", results)
    save("totals", sums)

if __name__ == "__main__":
    main()
