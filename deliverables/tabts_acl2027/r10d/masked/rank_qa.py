"""Rescore masked report answers without executing the archived submissions."""
from collections import Counter, defaultdict
from itertools import combinations, product
from statistics import fmean
from zipfile import ZipFile
import gzip
import json
import numpy as np

from classic.grade import grade, unique
from classic.t4.shape import schemas
from classic.t4.dispatch import reply, ANSWER
from .rank_inputs import ROOT, PLAN, SEEDS, MODELS
from .rank_metrics import prepare, by, write, tabulate

RECORDS = ROOT / "work.nosync/masked-ranks"
KEYS = ("edition", "slots", "model", "mode", "reader")
ORDER = ("ASC", "DESC")
CELLS = tuple(product(("fill","empty"), ("a","b"), ORDER))
MEASURES = ("success","mean","fail","missing","invalid","abstain","empty","empty_gold","bytes")

def record(r, uid, gold):
    raw = r["answers"].get(uid)
    obj, status = reply(uid, dict(task=ANSWER), json.dumps(raw))
    if uid not in r["answers"]:
        status = "missing"
    ok = int(r["code"] == 0 and status == "submitted" and grade(gold,obj["answer"]))
    return dict(correct=ok,fail=int(r["code"]!=0),missing=int(status=="missing"),
                invalid=int(status=="invalid"),abstain=int(status=="abstain"),
                empty=int(obj["answer"]==[]),empty_gold=int(gold["answer"]==[]),bytes=r["bytes"])

def collect():
    with ZipFile(ROOT/"output/Classic400-v4.6-controller-local.zip") as z:
        keys = {x["id"]:x["keys"] for x in map(json.loads,z.read("reference.jsonl").splitlines())}
        kept = {x["id"]:x["kept"] for x in map(json.loads,z.read("audit/reductions.jsonl").splitlines())}
        schema = json.loads(z.read("schema.json"))
    assert keys == {i:v[1] for i,v in schemas().items()}
    plan = list(map(json.loads,PLAN.read_text().splitlines()))
    hits = defaultdict(dict)
    batches, flags = [], []
    for (src,), groups in by(plan,"source").items():
        ids = {i for g in groups for i in g["requests"]}
        for seed in SEEDS:
            with gzip.open(RECORDS/f"{seed}-{src}.json.gz") as f:
                data = json.load(f,object_pairs_hook=unique)
            assert data["answers"].keys() == ids
            gold = {i:dict(keys=keys[i],answer=x) for i,x in data["answers"].items()}
            assert all(grade(g,g["answer"]) for g in gold.values())
            flags.extend([src, seed, error] for error in data["problems"])
            expected = set(product(range(len(groups)),CELLS))
            for r in data["runs"]:
                j = r["batch"]
                mode, reader, order = r["mode"], r["reader"], r["direction"]
                expected.remove((j,(mode,reader,order)))
                g = groups[j]
                assert (src,seed,g["tables"],g["requests"]) == (r["source"],r["seed"],r["tables"],r["arms"])
                assert r["answers"].keys() <= g["requests"].keys()
                batches.append(dict(source=src,seed=seed,batch=j,mode=mode,reader=reader,direction=order,
                                    exit=r["code"],expected=len(r["arms"]),actual=len(r["answers"])))
                for i, arms in g["requests"].items():
                    point = record(r,i,gold[i])
                    for arm in arms:
                        if arm == "full": assert set(g["tables"]) == set(schema[src])
                        if arm == "given": assert set(g["tables"]) == set(kept[i])
                        d = hits[i,arm,mode,reader]
                        assert (seed,order) not in d
                        d[seed,order] = point
            assert not expected
    write("batches",batches)
    print("exits", Counter(r["exit"] for r in batches), "flags", len(flags))
    if flags: raise ValueError(flags)
    assert len(hits) == 400*26*4 and len(batches) == 1824
    return hits

def collapse(hits):
    meta = {}
    for r in prepare():
        uid = r["id"]
        arm = "/".join(r[k] for k in KEYS[:3])
        base = {k:r[k] for k in ("id","source","family","sql","catalog")}
        meta[uid,arm] = dict(**base, **{k:r[k] for k in KEYS[:3]})
        for control in ("given","full"):
            meta[uid,control] = dict(**base,edition="control",slots="all",model=control)
    points = []
    for (uid,arm,mode,reader), cells in sorted(hits.items()):
        assert cells.keys() == set(product(SEEDS,ORDER))
        per = {f"s{s}_{o}":cells[s,o]["correct"] for s,o in product(SEEDS,ORDER)}
        points.append(dict(**meta[uid,arm],mode=mode,reader=reader,
                           success=min(per.values()),mean=fmean(per.values()),
                           **{k:fmean(x[k] for x in cells.values()) for k in MEASURES[2:]},**per))
    return points

def compare(rows):
    for (edition,b,mode,reader),group in by(rows,"edition","slots","mode","reader").items():
        if edition == "control":
            continue
        records = by(group,"model")
        for first, second in combinations(MODELS,2):
            a,c = [{x["id"]:x for x in records[m,]} for m in (first,second)]
            assert a.keys() == c.keys()
            pairs = Counter((r["success"],c[i]["success"]) for i,r in a.items())
            for unit in ("sql","family"):
                parts = by(a.values(),unit)
                gaps = np.array([fmean(x["success"]-c[x["id"]]["success"] for x in parts[k])
                                 for k in sorted(parts)])
                draws = np.random.default_rng(8039).choice(gaps,(10000,len(gaps))).mean(axis=1)
                lo,hi = np.quantile(draws,[.025,.975])
                yield dict(edition=edition,slots=b,mode=mode,reader=reader,first=first,second=second,
                           unit=unit,groups=len(gaps),gap=gaps.mean(),lo=lo,hi=hi,won=pairs[1,0],
                           lost=pairs[0,1],both=pairs[1,1],neither=pairs[0,0])

if __name__=="__main__":
    rows = collapse(collect())
    totals = tabulate(rows,KEYS,MEASURES)
    write("answers",rows)
    write("qa",totals)
    write("paired",list(compare(rows)))
    for r in totals:
        if r["slots"] in ("3","all") and r["edition"]!="4.6" and r["subset"]=="all" and r["unit"]=="sql":
            print(r["mode"],r["reader"],r["model"],*(round(r[k],4) for k in MEASURES[:3]))
