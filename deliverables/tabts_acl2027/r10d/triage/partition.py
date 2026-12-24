"""Measure the dependence of lexical scores on the historical partition and operation grain."""
from collections import Counter, defaultdict
from pathlib import Path
from statistics import fmean
from zipfile import ZipFile
import csv, json
import numpy as np
from .design import lexical
from .folds import BROAD
from .predict import fit
from switch.cards import packets
from switch.reading import resolve

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/"results/partition"

def read(f):
    with f.open()as h:return list(csv.DictReader(h))

def save(path,rows):
    with path.open("w")as h:
        w=csv.DictWriter(h,rows[0].keys(),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

def policies():
    expected={(r["id"],r["directory"]):set(r["tables"]) for r in map(json.loads,
              (ROOT/"results/switch/certificates.jsonl").read_text().splitlines())}
    checks=defaultdict(list)
    for i,k,p in packets():
        if not k.startswith("direct"):continue
        u=resolve(p["export_policy"])
        add={u} if u!="articles" or "An absent article entry" not in p["eligibility"] else set()
        checks[i].append((add,expected[i,u]))
    assert len(checks)==133 and all(len(v)==2 for v in checks.values())
    return checks

def inputs(edition,legacy):
    with ZipFile(ROOT/f"output/Classic400-v{edition}-controller-local.zip")as z:
        items=list(csv.DictReader(z.read("inventory.csv").decode().splitlines()))
        schema=json.loads(z.read("schema.json"))
        def lookup(f):return {r["id"]:r for r in map(json.loads,z.read(f+".jsonl").splitlines())}
        requests=lookup("requests")
        signatures=lookup("audit/reductions")
    for r in items:
        i=r["id"]
        prev=legacy["q"+i[1:]]
        assert prev["family"]==r["family"] and prev["source"]==r["source"]
        r["category"]=BROAD[r["family"]]
        r["stratum"]="new" if i.startswith("c")else ("in" if int(prev["selected"])else "out")
        r["prompt"]=requests[i]["prompt"]
        r["kept"]=set(signatures[i]["kept"])
        r["named"]=set(signatures[i]["named"])
        r["declared"]={t if t!="meter_readings"else "meter_readings_benchmark"for t in prev["given"].split()} if i.startswith("q")else r["kept"]
        assert r["kept"]<=r["declared"]<=r["named"]
    assert Counter(r["stratum"]for r in items)=={"in":245,"out":148,"new":7}
    return schema,items

def predictions(edition,legacy,policy):
    schema,items=inputs(edition,legacy)
    for src,names in schema.items():
        rows=[r for r in items if r["source"]==src]
        prompts=[r["prompt"]for r in rows]
        labels={tag:np.array([[t in r[tag] for t in names]for r in rows],float)for tag in ("kept","named","declared")}
        for field in ("family","category"):
            for fold in sorted({r[field]for r in rows}):
                test=np.array([r[field]==fold for r in rows])
                for pool in ("all","prior251"):
                    train=np.array([r[field]!=fold and (pool=="all" or r["stratum"]=="in")for r in rows])
                    selected=[r for r,m in zip(rows,train) if m]
                    for label in ("sql_group","answer_group"):
                        assert not {r[label] for r in rows if r[field]==fold}&{r[label]for r in selected}
                    freq=Counter(r["sql_group"] for r in selected)
                    assert freq
                    weights=np.array([1/freq[r["sql_group"]]if flag else 0. for r,flag in zip(rows,train)])
                    kernel=lexical(prompts,train,weights)
                    for target,y in labels.items():
                        values=fit(train,y,weights,kernel)
                        prior=np.broadcast_to(np.average(y[train],weights=weights[train],axis=0),values.shape)
                        for method,score in (("lex",values),("prior",prior)):
                            for j,s in zip(np.nonzero(~train)[0],score,strict=True):
                                if not test[j]:continue
                                r=rows[j]
                                i=r["id"]
                                chosen={t for t,x in zip(names,s,strict=True)if x>=.5}
                                gold=r["kept"]
                                hits=all(chosen|add==want for add,want in policy.get(i,()))
                                if i in policy:assert hits==(chosen==gold)
                                yield dict(edition=edition,pool=pool,holdout=field,target=target,method=method,
                                           id=i,source=src,family=r["family"],category=r["category"],sql=r["sql_group"],
                                           stratum=r["stratum"],train=len(selected),train_sql=len(freq),
                                           guess=" ".join(sorted(chosen)),exact=int(chosen==gold),
                                           covered=int(gold<=chosen),extra=len(chosen-gold),cost=len(chosen),
                                           both=int(hits)if i in policy else "")

def summarize(rows):
    grouped=defaultdict(list)
    keys=("edition","pool","holdout","target","method")
    for r in rows:grouped[tuple(r[k]for k in keys)].append(r)
    assert len(grouped)==48
    for k,group in grouped.items():
        assert len(group)==len({r["id"]for r in group})==400
        for sub in ("all","in","out","new",0,1,2,3,4):
            g=[r for r in group if sub in ("all",r["stratum"],r["category"])]
            docs=[r["both"]for r in g if r["both"]!=""]
            for unit in ("id","family","sql"):
                units=defaultdict(list)
                for r in g:units[r[unit]].append(r)
                def avg(f):
                    return fmean(fmean(r[f]for r in v)for v in units.values())
                yield dict(zip(keys,k),subset=sub,unit=unit,units=len(units),questions=len(g),
                           exact=avg("exact"),covered=avg("covered"),cost=avg("cost"),extra=avg("extra"),
                           paired_n=len(docs),paired_ok=sum(docs))

def main():
    DEST.mkdir(exist_ok=True)
    legacy={r["id"]:r for r in read(ROOT/"results/necessity/classic2-metadata.csv")}
    assert len(legacy)==400 and sum(int(v["selected"]) for v in legacy.values())==251
    policy=policies()
    cells=[r for ed in ("4.6","5.0")for r in predictions(ed,legacy,policy)]
    expected={(r["id"],r["method"],r["train"]):r for r in read(ROOT/"results/reading50/cases.csv")
              if r["method"]in ("lex","prior") and r["budget"]=="blind"}
    assert len(expected)==2400
    for r in cells:
        if r["pool"]=="all" and r["holdout"]=="family":
            v=expected[r["id"],r["method"],r["target"]]
            assert r["guess"]==v["old" if r["edition"]=="4.6"else "new"]
    summary=list(summarize(cells))
    save(DEST/"predictions.csv",cells)
    save(DEST/"means.csv",summary)
    for v in summary:
        if v["unit"]=="family"and v["target"]=="kept"and v["method"]=="lex"and v["subset"]in ("all","out"):
            print(*(v[k]for k in ("edition","pool","holdout","subset","units","questions")),
                  round(v["exact"],4),round(v["covered"],4),v["paired_ok"],v["paired_n"])

if __name__=="__main__":main()
