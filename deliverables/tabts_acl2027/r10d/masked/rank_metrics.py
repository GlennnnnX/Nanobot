"""Rescore a frozen prediction against references, least sets and finite-panel answer bounds."""
from collections import defaultdict
from statistics import fmean
from zipfile import ZipFile
import csv
import json

from .rank_inputs import ROOT, MODELS, PLAN, raw

OUT = ROOT / "results/ranking"
METRICS = ("named", "planned", "least", "cover", "capacity", "required_hits",
           "extra_named_hits", "irrelevant", "named_cover", "exact")

def load(path):
    with path.open() as f:
        return list(csv.DictReader(f))

def write(name, rows):
    OUT.mkdir(exist_ok=True, parents=True)
    with (OUT / (name + ".csv")).open("w") as f:
        w = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

def by(rows, *keys):
    grouped = defaultdict(list)
    for x in rows:
        grouped[tuple(x[k] for k in keys)].append(x)
    return grouped

def rate(rows, key, unit):
    return fmean(fmean(x[key] for x in cell) for cell in by(rows,unit).values())

def f1(p, t):
    return 2 * len(p & t) / (len(p) + len(t))

def prepare():
    assert PLAN.read_text() == raw()
    with ZipFile(ROOT / "output/Classic400-v4.6-controller-local.zip") as z:
        labels = {r["id"]: r for r in map(json.loads,z.read("audit/reductions.jsonl").splitlines())}
        info = {r["id"]:r for r in csv.DictReader(z.read("inventory.csv").decode().splitlines())}
        schemas = json.loads(z.read("schema.json"))
    optimized = {x["id"]:set(x["scans"].split()) for x in load(ROOT/"results/reading50/plans.csv")
                 if x["program"] == "full"}
    caps = {(r["id"],frozenset(r["tables"].split())):int(r["correct"])/int(r["states"])
            for r in load(ROOT/"results/universe/joint-options.csv")}
    for packet in map(json.loads, PLAN.read_text().splitlines()):
        src = packet["source"]
        p = frozenset(packet["tables"])
        for uid, methods in packet["requests"].items():
            rec, meta = labels[uid], info[uid]
            u, k = (set(rec[j]) for j in ("named","kept"))
            assert k <= optimized[uid] <= u
            # A necessary table can be invisible on this finite population.
            assert not k <= p or caps[uid,p] == 1
            for arm in methods:
                if arm in ("full","given"):
                    continue
                ed, ranker, slots = arm.split("/")
                assert len(p) == min(int(slots),len(schemas[src]))
                yield dict(edition=ed, slots=slots, model=ranker, id=uid, source=src,
                           family=meta["family"], sql=meta["sql_group"], catalog=len(schemas[src]),
                           selected=" ".join(sorted(p)), named=f1(p,u), planned=f1(p,optimized[uid]),
                           least=f1(p,k), cover=int(k<=p), capacity=caps[uid,p],
                           required_hits=len(p & k), extra_named_hits=len(p & (u-k)),
                           irrelevant=len(p - u), named_cover=int(u<=p), exact=int(p==k))

def tabulate(rows, keys, metrics):
    stats = []
    for tag, group in by(rows,*keys).items():
        assert len(group) == len({r["id"] for r in group}) == 400
        def append(unit, subset, source, g):
            stats.append(dict(**dict(zip(keys,tag)), unit=unit, subset=subset, source=source,
                              n=len(g), programs=len(by(g,"sql")), **{k:rate(g,k,unit) for k in metrics}))
        for unit in ("id","family","sql","source"):
            append(unit,"all","all",group)
        if tag[1] in ("2","3","4"):
            append("sql","nonsaturated","all",[x for x in group if x["catalog"] > int(tag[1])])
        for (src,), part in by(group,"source").items():
            append("sql","only",src,part)
            append("sql","without",src,[x for x in group if x["source"] != src])
    return stats

def checks(stats):
    full = {(r["slots"], r["model"]):r for r in stats if r["unit"] == "sql" and
            r["subset"] == "all" and r["edition"] == "5.0"}
    earlier = load(ROOT / "results/missing/comparisons.csv")
    for v in earlier:
        if v["corpus"] != "core" or v["evidence"] != "none" or v["b"] == "1":
            continue
        a,b = (full[v["b"],v[t]] for t in ("a","b_system"))
        for k,col in (("named","named" if v["metric"] == "f1" else "named_cover"),
                      ("actual","least" if v["metric"] == "f1" else "cover")):
            assert abs(a[col]-b[col]-float(v[k])) < 1e-12
    assert len(full) == 12

if __name__ == "__main__":
    rows = list(prepare())
    assert len(rows) == 400 * 24
    stats = tabulate(rows, ("edition","slots","model"), METRICS)
    checks(stats)
    write("selection",rows)
    write("systems",stats)
    for r in sorted(stats, key=lambda r:(r["edition"],r["slots"],r["model"])):
        if r["unit"] == "sql" and r["subset"] == "all":
            print(r["edition"], r["slots"], r["model"], *(round(r[k]*100,2) for k in METRICS[:5]))
