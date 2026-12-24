"""Compute positive lower bounds from the published audit tables alone."""
import csv
from collections import defaultdict, Counter
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "results/variants"

def read(name):
    with (FOLDER / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))

def save(name, rows):
    with (FOLDER / (name + ".csv")).open("w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        out.writeheader()
        out.writerows(rows)

def bounds(lower, upper):
    assert all(l <= u for l, u in zip(lower, upper))
    necessary = set.union(*lower)
    return dict(forced=len(necessary), least=min(len(x) for x in upper),
                largest=max(len(x) for x in upper), named=len(set.union(*upper)),
                changes=int(any(necessary - u for u in upper)),
                per_reading=max(0, len(necessary) - min(map(len, upper))),
                premium=max(0, len(necessary) - max(map(len, upper))),
                closed=int(lower == upper))

def report():
    physical, outputs = defaultdict(dict), defaultdict(list)
    for x in read("supports"):
        physical[x["id"]][x["reading"]] = set(x["tables"].split("|"))
    for x in read("deletions"):
        outputs[x["id"]].append(x)
    cases = {}
    for x in sorted(read("inventory"), key=lambda x: x["id"]):
        if int(x["distinct"]) > 1:
            cases.setdefault((x["group"], x["question_set"]), x)
    assert len({x["id"] for x in cases.values()}) == len(cases)
    assert outputs.keys() == {x["id"] for x in cases.values() if x["varies"] == x["in_budget"] == "1"}
    scores, totals = [], []
    for mode in ("all", "partial", "clean", "declared", "unlimited"):
        for x in cases.values():
            uid = x["id"]
            rows = outputs.get(uid, [])
            names = physical[uid]
            lower = {k: set() for k in names}
            usable = set()
            status = "same" if x["varies"] == "0" else "size"
            if rows:
                status = rows[0]["status"]
                assert rows[0]["arm"] == "base"
                if mode == "unlimited" and any(v["limit"] == "1" for v in rows):
                    status = "limited"
                for r in rows:
                    if status != "ok" or r["status"] != "ok" or r["arm"] == "base":
                        continue
                    if mode in {"partial", "clean", "declared"} and r["arm"] == "all":
                        continue
                    if mode in {"clean", "declared"} and (r["base_fk"], r["test_fk"]) != ("clean", "clean"):
                        continue
                    if mode == "declared" and r["fk_tables"] == "0":
                        continue
                    usable.add((r["table"], r["arm"]))
                    if r["separated"] == "1":
                        lower[r["reading"]].add(r["table"])
            scores.append(dict(mode=mode, group=x["group"], id=uid, db=x["db"], state=status,
                               variants=len(usable), **bounds(list(lower.values()), list(names.values()))))
        for group in ("accepted", "rejected", "arcs"):
            block = [v for v in scores if v["mode"] == mode and v["group"] == group]
            row = dict(mode=mode, group=group, n=len(block), attempted=sum(v["id"] in outputs for v in block),
                       stable=sum(v["state"] == "ok" for v in block),
                       tested=sum(bool(v["variants"]) for v in block))
            for k in ("changes", "per_reading", "premium", "closed"):
                row[k] = sum(v[k] > 0 for v in block)
            totals.append(row)
            print(*row.values())
            if mode == "all":
                print(Counter(v["state"] for v in block))
    save("bounds", scores)
    save("summary", totals)

if __name__ == "__main__":
    report()
