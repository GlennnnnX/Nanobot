"""Resolve a document with an explicit calendar rule and check the blinded readings."""
from collections import defaultdict,Counter
from datetime import date
from hashlib import sha256
from statistics import fmean
from pathlib import Path
import csv,json,re
from .cards import BASE,packets,schedule,LOOKUPS

OUT=BASE/"results/switch"
READERS=BASE/"review/switch53"

def resolve(doc):
    if doc.startswith("Export date"):
        dates=re.findall(r"\d{4}-\d{2}-\d{2}",doc)
        day,boundary=map(date.fromisoformat,dates)
        route=re.findall(r"follow (\w+)\.",doc)
        name=route[int(day>=boundary)]
        doc=doc.split(name+" policy. ")[1].split(" policy. ")[0]
    key,=re.findall(r"The (\w+) directory may omit",doc)
    return key

def task():
    gold={(r["id"],r["directory"]):frozenset(r["tables"])
          for r in map(json.loads,(OUT/"certificates.jsonl").read_text().splitlines())}
    with (BASE/"work.nosync/classic46/controller/inventory.csv").open()as f:
        info={x["id"]:x for x in csv.DictReader(f)}
    data={}
    for i,tag,p in packets():
        v=info[i]
        src=p["source"]
        f,a,b=LOOKUPS[src]
        u=resolve(p["export_policy"])
        cutoff,day=schedule(p["prompt"])
        kind="before"if day<cutoff else "after"if day>cutoff else "boundary"
        if tag.startswith("dated"):
            x,y,r=map(int,tag[5:])
            active=r^int(day>=cutoff)
            bit=(x,y)[active]
        else:bit=int(tag[-1])
        assert u==(a,b)[bit]
        data[i,tag]=dict(id=i,tag=tag,source=src,family=v["family"],sql_group=v["sql_group"],
                         answer_group=v["answer_group"],date=kind,directory=u,
                         changes=int(gold[i,a]!=gold[i,b]),want=gold[i,u])
    return data

def readers():
    for name in ("initial","submissions"):
        for line in (READERS/(name+".sha256")).read_text().splitlines():
            h,k=line.split("  ")
            assert sha256((BASE/k).read_bytes()).hexdigest()==h
    match=json.loads((READERS/"lookup.json").read_text())
    valid={(i,k):set(p["schema"])for i,k,p in packets()}
    out={}
    for letter in ("A","B"):
        predictions={}
        for r in map(json.loads,(READERS/("reader"+letter)/"blind.jsonl").read_text().splitlines()):
            assert set(r)=={"ticket","tables"}
            key=tuple(match[r["ticket"]])
            t=r["tables"]
            assert key not in predictions
            assert t is None or (type(t)is list and set(t)<=valid[key]and len(t)==len(set(t)))
            predictions[key]=None if t is None else frozenset(t)
        assert predictions.keys()==valid.keys()
        out[letter]=predictions
    return out

def save(name,rows):
    with (OUT/(name+".csv")).open("w")as f:
        w=csv.DictWriter(f,list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

def audit():
    gold=task()
    judgments=readers()
    rows=[]
    for k,r in gold.items():
        a,b=(judgments[g][k]for g in ("A","B"))
        y=r["want"]
        text=lambda x:" ".join(sorted(x))if x is not None else "abstain"
        rows.append(dict(r,want=text(y),a=text(a),b=text(b),hit_a=int(a==y),hit_b=int(b==y),
                         both=int(a==b==y),shared_error=int(a==b!=y),neither=int(a!=y!=b)))
    save("blind",rows)
    for group in ("direct","reverse","dated"):
        p=[r for r in rows if r["tag"].startswith(group)]
        for field in ("hit_a","hit_b","both","shared_error","neither"):
            err=Counter(r["id"]for r in p if not r[field])
            print(group,field,sum(r[field]for r in p),len(p),133-len(err))
    print(Counter(r["id"]for r in rows if r["shared_error"]).most_common(20))
    print(Counter(r["id"]for r in rows if r["neither"]).most_common(20))

if __name__=="__main__":audit()
