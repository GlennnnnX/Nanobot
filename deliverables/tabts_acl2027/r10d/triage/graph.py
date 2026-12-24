"""Audit connectivity assumptions with a tiny exhaustive selector."""
from collections import defaultdict
from hashlib import sha256
from itertools import combinations
from math import fsum
from statistics import fmean
from zipfile import ZipFile
import json
import numpy as np
from .cross_catalog import matrix,core,read
from .predict import FIXED,leave_family,leave_domain
from .design import ROOT
from .readers import save

OUT=ROOT/"results/graph"
def edge(a,b):return tuple(sorted((a,b)))

def graphs(columns,fk):
    fields={t:{tuple(c.split())for c in s.split(", ")}for t,s in columns.items()}
    refs=[(t,u,k)for t in columns for _,u,k in fk.get(t,[])]
    direct={edge(t,u)for t,u,_ in refs}
    extra=set()
    for t,u,k in refs:
        for x,y,a in refs:
            if x!=t and (u,k)==(y,a):extra.add(edge(x,t))
        for cols,target,_ in fk.get(u,[]):
            if set(cols.split())<=set(k.split()):extra.add(edge(t,target))
    for t,u in combinations(fields,2):
        if any(c=="id"or c.endswith("_id")for c,_ in fields[t]&fields[u]):extra.add(edge(t,u))
    return {"declared":direct,"extended":direct|extra}

def connected(tables,edges):
    unseen=set(tables)
    if len(unseen)<2:return True
    seen={unseen.pop()}
    while True:
        more={x for x in unseen if any(edge(x,v)in edges for v in seen)}
        if not more:return not unseen
        seen.update(more)
        unseen-=more

def choices(tables,graph):
    pools={k:[]for k in ("free",*graph)}
    for n in range(len(tables)+1):
        for p in combinations(tables,n):
            pools["free"].append(p)
            for k,v in graph.items():
                if connected(p,v):pools[k].append(p)
    return pools

def choose(pool,d,order,k):
    def objective(p):
        cost=fsum(d[t]-(0.5 if k is None else 0.)for t in p)
        return round(cost,12),len(p),tuple(sorted((-order[t]for t in p),reverse=True))
    a=max((p for p in pool if k is None or len(p)==k),key=objective,default=None)
    return a

def predictions(data,src,x):
    for j,method in enumerate(FIXED):yield method,x["scores"][:,:,j]
    path=ROOT/"work.nosync/triage/revision50/results/triage"/(src+".npz")
    with np.load(path,allow_pickle=False)as f:
        b={k:f[k]for k in f.files}
    b["weights"]=x["weights"]
    yield "lex",leave_family(b,"kept")["lex"]
    yield "transfer",leave_domain(data,src,"kept")

def score():
    data=matrix(core())
    with ZipFile(ROOT/"output/Classic400-v5.0-selection-local.zip")as z:
        schema=json.loads(z.read("schema.json"))
        fk=json.loads(z.read("contract.json"))["foreign_keys"]
    inputs=ROOT/"results/reading50/predictions.csv"
    check={(r["id"],r["method"],r["budget"]):set(r["chosen"].split())for r in read(inputs)if
           r["train"]==("none"if r["method"]in FIXED else "kept")and r["method"]in (*FIXED,"lex","transfer")}
    rows=[]
    edges=[]
    for src,x in data.items():
        tables=list(x["tables"])
        rank={t:j for j,t in enumerate(sorted(tables,key=lambda t:sha256(f"fixed-232/{src}/{t}".encode()).hexdigest()))}
        graph=graphs(schema[src],fk)
        for t,u in sorted(graph["extended"]):
            edges.append(dict(source=src,left=t,right=u,declared=int((t,u)in graph["declared"])))
        pools=choices(tables,graph)
        for method,scores in predictions(data,src,x):
            for j,i in enumerate(x["keys"]):
                goal={t for t,v in zip(tables,x["kept"][j])if v}
                d=dict(zip(tables,scores[j]))
                for b in (["k"]if method in FIXED else ["k","blind"]):
                    free=check.pop((i,method,b))
                    for g,pool in pools.items():
                        best=choose(pool,d,rank,len(goal)if b=="k"else None)
                        pred=set(best or [])
                        if g=="free":assert pred==free,(i,method,b,pred,free)
                        hit=int(pred==goal)
                        rows.append(dict(id=i,source=src,method=method,budget=b,graph=g,
                             eligible=int(g=="free"or connected(goal,graph[g])),
                             feasible=int(best is not None),exact=hit,cover=int(pred>=goal),size=len(pred),
                             gain=int(hit and free!=goal),loss=int(not hit and free==goal),
                             choice=" ".join(sorted(pred))))
    assert not check and len(rows)==9600
    return rows,edges

def run():
    rows,edges=score()
    groups=defaultdict(list)
    for r in read(ROOT/"results/reading50/predictions.csv"):
        if r["method"]=="lex"and r["train"]=="kept"and r["budget"]=="blind":groups[r["family"]].append(r["id"])
    family={i:g for g,v in groups.items()for i in v}
    assert len(family)==400 and len(groups)==30
    buckets=defaultdict(list)
    for r in rows:buckets[r["method"],r["budget"],r["graph"]].append(r)
    summary=[]
    for key,entries in buckets.items():
        means=defaultdict(list)
        for r in entries:means[family[r["id"]]].append(r["exact"])
        summary.append(dict(method=key[0],budget=key[1],graph=key[2],
              **{k:sum(r[k]for r in entries)for k in ("eligible","feasible","exact","cover","size","gain","loss")},
              macro=fmean(fmean(v)for v in means.values())))
    OUT.mkdir(exist_ok=True)
    for k,v in (("pairs",edges),("proposals",rows),("summary",summary)):save(OUT/(k+".csv"),v)
if __name__=="__main__":run()
