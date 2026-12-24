"""Compute the core table both per request and under the frozen alternative weightings."""
from collections import defaultdict
import csv
from statistics import fmean
import numpy as np
from .readers import aggregate,save
from .repeat import ROOT

BASE=ROOT/"results"
OUT=BASE/"reading50"

def rows(path):
    with path.open()as f:return list(csv.DictReader(f))

def labels():
    groups=defaultdict(list)
    for r in rows(OUT/"predictions.csv"):
        if r["budget"]!="blind"or r["train"]!="kept" and r["method"]!="lex":continue
        keys={k:r[k]for k in ("id","source","family","answer_group","sql_group")}
        groups[r["method"],r["train"],"0.5"].append(dict(**keys,exact=int(r["kept_exact"]),
            cover=int(r["kept_sufficient"]),size=int(r["predicted"])))
        if r["method"]=="lex"and r["train"]=="kept":
            groups["all","none","all"].append(dict(**keys,exact=int(r["total"]==r["kept_count"]),
                                                   cover=1,size=int(r["total"])))
    meta={v["id"]:{k:v[k]for k in ("id","source","family","answer_group","sql_group")}
          for v in groups["all","none","all"]}
    for r in rows(OUT/"cases.csv"):
        if r["method"]=="lex" and r["budget"]=="3":
            groups["lex",r["train"],"3"].append(dict(**meta[r["id"]],exact=int(r["last"]),
                    cover=int(r["cover2"]),size=len(r["new"].split())))
    for g in groups.values():
        assert len({r["id"]for r in g})==len(g)==400
    return groups

def differences(groups):
    def means(name,k):
        bins=defaultdict(list)
        for r in groups[name]:bins[r["family"]].append(r[k])
        assert len(bins)==30
        return np.array([fmean(bins[h])for h in sorted(bins)])
    trials=np.random.default_rng(40327).integers(30,size=(10000,30))
    for cap in ("0.5","3"):
        a="lex","kept",cap
        for target in ("declared","named"):
            b="lex",target,cap
            for k in ("exact","cover","size"):
                d=means(a,k)-means(b,k)
                lo,hi=np.quantile(d[trials].mean(axis=1),[.025,.975])
                yield dict(other=target,budget=cap,metric=k,diff=d.mean(),lo=lo,hi=hi)

def run():
    data=labels()
    summary=[]
    for name,cases in sorted(data.items()):
        for r in aggregate(cases,("exact","cover","size")):
            summary.append(dict(zip(("method","train","budget"),name),**r))
    save(OUT/"table.csv",summary)
    save(OUT/"intervals.csv",list(differences(data)))
    for v in summary:
        if v["unit"]=="family":print(*(round(k,4)if isinstance(k,float)else k for k in v.values()))

if __name__=="__main__":
    assert __debug__
    run()
