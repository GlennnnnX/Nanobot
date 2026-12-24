"""Verify all denied opens and the whole-schema controls. No code from a solver is run."""
from collections import defaultdict
from zipfile import ZipFile
import gzip
import json
from .rank_inputs import PLAN, ROOT
from .rank_metrics import load, by, write, rate

ARMS = ["all",*(k+"-"+b for b in ("3","blind","k") for k in ("named","declared","kept")),
        "bm25-k","bge-k","given"]

def check():
    with ZipFile(ROOT/"output/Classic400-v4.6-controller-local.zip") as z:
        src = {q["id"]:q["source"] for q in map(json.loads,z.read("requests.jsonl").splitlines())}
        catalogs = json.loads(z.read("schema.json"))
        kept = {q["id"]:q["tables"] for q in map(json.loads,z.read("audit/minimum.jsonl").splitlines())}
    old = defaultdict(set)
    for r in map(json.loads,(ROOT/"selectqa/plan.jsonl").read_text().splitlines()):
        old[src[r["id"]],tuple(r["tables"])].add(r["id"])
    for i,t in kept.items():
        old[src[i],tuple(t)].add(i)
    new = {(r["source"],tuple(r["tables"])):set(r["requests"]) for r in map(json.loads,PLAN.read_text().splitlines())}
    for name, plan, seed, count in (("previous",old,8011,110),("fixed",new,8219,216)):
        expected = {(s,t,a):ids for (s,t),ids in plan.items() if set(t)<set(catalogs[s]) for a in ("a","b")}
        assert len(expected)==count
        for s in sorted(catalogs):
            with gzip.open(ROOT/f"results/strict/{name}-{s}.json.gz") as f:
                runs = json.load(f)
            for r in runs:
                assert expected.pop((s,tuple(r["tables"]),r["reader"]))==set(r["items"])
                v, = r["checks"]
                assert (v["seed"],v["direction"],v["code"])==(seed,"ASC",78)
                assert v["denied"] in set(catalogs[s])-set(r["tables"])
        assert not expected
    return catalogs

def summarize(rows, kind, group):
    summaries = []
    for tag,g in sorted(by(rows,*group).items()):
        assert len(g)==len({r["id"] for r in g})==400
        s = rate(g,"strict","sql")
        summaries.append(dict(study=kind,method="/".join(tag),denied=sum(r["denied"] for r in g),
                              correct=sum(r["strict"] for r in g),sql=s))
    return summaries

def main():
    catalogs = check()
    archive = [r for r in load(ROOT/"results/masked/per-request.csv") if r["mode"]=="fill"]
    assert {r["arm"] for r in archive}==set(ARMS)
    for r in archive:
        r["denied"] = int(float(r["tables"])<len(catalogs[r["source"]]))
        r["strict"] = 0 if r["denied"] else int(r["success"])
        r["sql"] = r["sql_group"]
    totals = summarize(archive,"previous",("arm","reader"))
    new = ROOT/"results/ranking/answers.csv"
    if new.exists():
        records = [r for r in load(new) if r["mode"]=="fill"]
        access = {(i,arm):len(row["tables"]) for row in map(json.loads,PLAN.read_text().splitlines())
                  for i,names in row["requests"].items() for arm in names}
        for r in records:
            arm = r["model"] if r["edition"]=="control" else "/".join(r[k] for k in ("edition","model","slots"))
            r["denied"] = int(access[r["id"],arm]<len(catalogs[r["source"]]))
            r["strict"] = 0 if r["denied"] else int(r["success"])
        totals.extend(summarize(records,"fixed",("edition","slots","model","reader")))
    write("strict",totals)
    print(len(totals),"settings",[(x["method"],x["correct"]) for x in totals if "-3/" in x["method"]])

if __name__=="__main__":
    main()
