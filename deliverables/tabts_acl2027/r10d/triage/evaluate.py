"""Family-balanced descriptive retrieval scores and paired family resampling intervals."""
from collections import defaultdict
from itertools import combinations
import csv
import numpy as np
from .predict import LABELS,BASE

UNITS=("family","id","sql_group","answer_group")
MEASURES=("exact","sufficient","f1","missing","extra","count")


def write(name,items):
    with (BASE/(name+".csv")).open("w")as f:
        out=csv.DictWriter(f,list(items[0]),lineterminator="\n")
        out.writeheader()
        out.writerows(items)


def averages(rows,unit,label):
    by=defaultdict(list)
    for r in rows:
        by[r[unit]].append([float(r[label+"_"+k])for k in MEASURES]+[int(r["predicted"]),float(r["random"])])
    return np.stack([np.mean(g,axis=0)for _,g in sorted(by.items())])


def analyze(rows):
    groups=defaultdict(list)
    for r in rows:
        groups[r["fold"],r["method"],r["train"],r["budget"]].append(r)
    scores=[]
    detail=[]
    blocks={}
    cols=[*MEASURES,"predicted","uniform_k"]
    def metrics(x):
        return {k:round(v,9)for k,v in zip(cols,x,strict=True)}
    for (f,m,t,b),items in sorted(groups.items()):
        assert len(items)==len({x["id"]for x in items})==400
        info=dict(fold=f,method=m,train=t,budget=b)
        for unit,n in zip(UNITS,[30,400,383,341],strict=True):
            for label in LABELS:
                a=averages(items,unit,label)
                assert len(a)==n
                scores.append(dict(**info,target=label,unit=unit,groups=n,**metrics(a.mean(0))))
                if unit=="family"and label=="kept":
                    blocks[f,m,t,b]=a
                    for fam,x in zip(sorted(set(r["family"]for r in items)),a,strict=True):
                        detail.append(dict(**info,family=fam,**metrics(x)))
    write("rates",scores)
    write("families",detail)
    pairs=[]
    rng=np.random.default_rng(40327)
    draws=rng.integers(0,30,(10000,30))
    for f,m,t,b in sorted(blocks):
        if t!="kept":continue
        for earlier,later in combinations(LABELS,2):
            diff=blocks[f,m,later,b]-blocks[f,m,earlier,b]
            for z,k in enumerate(cols[:-1]):
                delta=diff[:,z]
                lo,hi=np.quantile(delta[draws].mean(1),[.025,.975])
                pairs.append(dict(fold=f,method=m,budget=b,metric=k,first=earlier,second=later,
                   delta=round(delta.mean(),9),lo=round(lo,9),hi=round(hi,9),
                   up=int(sum(delta>1e-10)),down=int(sum(delta< -1e-10))))
    write("contrasts",pairs)
    for s in scores:
        if s["unit"]=="family"and s["target"]=="kept"and (s["budget"]=="blind"or s["fold"]=="fixed"):
            print(s["fold"],s["method"],s["train"],*(round(s[k],3)for k in ("exact","sufficient","f1","missing","extra")))
    for z in pairs:
        if z["metric"]=="exact"and z["budget"]=="blind"and z["method"]=="lex":print(z)


if __name__=="__main__":
    with (BASE/"predictions.csv").open()as f:analyze(list(csv.DictReader(f)))
