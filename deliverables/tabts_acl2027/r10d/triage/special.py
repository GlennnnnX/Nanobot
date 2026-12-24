"""Check the input hashes for each model and rescore fixed ranking outputs offline."""
from hashlib import sha256
from zipfile import ZipFile
import json
import numpy as np
from .cross_catalog import core
from masked.rank_metrics import by, load, f1, tabulate, ROOT
from .readers import save

OUT = ROOT/"results/special"
METRICS = ("least","named","planned","cover","exact","capacity","size","missed","extra","named_extra")

def scores(name):
    with ZipFile(ROOT/"output/Classic400-v5.0-selection-local.zip") as z:
        prompts = {r["id"]:r for r in map(json.loads,z.read("requests.jsonl").splitlines())}
        schemas = json.loads(z.read("schema.json"))
    for row in load(OUT/f"{name}.csv"):
        uid,t,src = row["id"],row["table"],row["source"]
        assert src==prompts[uid]["source"]
        cols = [s.split()[0] for s in schemas[src][t].split(", ")]
        docs = [(t+a+b.join(cols)).replace("_"," ") for a,b in ((": ",", "),(" "," "))]
        h = sha256(json.dumps([prompts[uid]["prompt"],docs]).encode()).hexdigest()
        assert row["hash"]==h
        yield row

def selections(name):
    entries = by(scores(name),"id")
    assert len(entries)==400
    scans = {r["id"]:set(r["scans"].split()) for r in load(ROOT/"results/reading50/plans.csv")
             if r["program"]=="full"}
    caps = {(r["id"],frozenset(r["tables"].split())):int(r["correct"])/int(r["states"])
            for r in load(ROOT/"results/universe/joint-options.csv")}
    for src,data in core():
        path = ROOT/"work.nosync/triage/revision50/results/triage"/(src+".npz")
        with np.load(path,allow_pickle=False) as z: families = list(map(str,z["family"]))
        tables = list(map(str,data["tables"]))
        for j,i in enumerate(map(str,data["keys"])):
            r = entries[i,]
            assert len(r)==len(tables) and {x["table"] for x in r}==set(tables)
            k,u = [set(t for t,v in zip(tables,data[key][j]) if v) for key in ("kept","named")]
            for col in (("score",) if name=="rerank" else ("score","spaces")):
                values = {x["table"]:float(x[col]) for x in r}
                if col=="spaces" and name=="bge":
                    assert max(abs(values[t]-data["scores"][j,n,1]) for n,t in enumerate(tables))<2e-6
                order = sorted(tables,key=lambda t:(-round(values[t],12),
                             sha256(f"fixed-232/{src}/{t}".encode()).hexdigest()))
                sizes = {"2":2,"3":3,"4":4,"given":len(k)}
                if name=="rerank":sizes["zero"]=sum(x>0 for x in values.values())
                for tag,n in sizes.items():
                    p = frozenset(order[:n])
                    yield dict(model=name,slots=tag,format=col,id=i,source=src,sql=data["sql_group"][j],
                               family=families[j],catalog=len(tables),selected=" ".join(sorted(p)),
                               least=f1(p,k),named=f1(p,u),planned=f1(p,scans[i]),cover=int(k<=p),
                               exact=int(k==p),capacity=caps[i,p],size=len(p),missed=len(k-p),
                               extra=len(p-k),named_extra=len(p & (u-k)))

def report(names):
    rows = [r for name in names for r in selections(name)]
    stats = tabulate(rows,("model","slots","format"),METRICS)
    for r in stats:
        if r["subset"]=="all" and r["unit"]=="sql" and r["slots"] not in ("2","4"):
            print(r["model"],r["format"],r["slots"],*(round(r[k]*100,2) for k in METRICS[:6]))
    return rows,stats

if __name__=="__main__":
    rows,stats = report(("bge","schema","rerank"))
    save(OUT/"selection.csv",rows)
    save(OUT/"systems.csv",stats)
