"""Hold the proposed sets fixed when changing the scoring target."""
from collections import defaultdict
from statistics import fmean
from zipfile import ZipFile
import csv,json
import numpy as np
from .design import labels,LABELS,ROOT
from .readers import save

def load(k):
    with (ROOT/"results"/(k+".csv")).open()as f:return list(csv.DictReader(f))

def proposals(version):
    rows=load("graded/utility/per-request" if version=="4.6" else "reading50/predictions")
    for r in rows:
        a,b=r["train"],r["budget"]
        if r["method"]!="lex"or a not in LABELS or b not in ("3","blind","k"):continue
        yield (r["id"],a,b),set(r["chosen"].split())
        if b=="blind"and version=="5.0":
            yield (r["id"],a,"3"),set(r["rank"].split()[:3])

def f1(y,p):
    return 2*len(y&p)/(len(y)+len(p))

def ceilings(target):
    # Enumerate every proposal at each cardinality, independently of the learner.
    from itertools import combinations
    from math import comb
    schemas={r["source"]:set(r["rank"].split())for r in load("reading50/predictions")}
    for i,r in sorted(target.items()):
        least=set(r["kept"])
        catalog=schemas[r["source"]]
        for t in LABELS:
            ref=set(r[t])
            assert least<=ref<=catalog
            for k in range(1,len(catalog)+1):
                candidates=list(map(set,combinations(sorted(catalog),k)))
                maximum=max(f1(ref,p)for p in candidates)
                best=[p for p in candidates if f1(ref,p)==maximum]
                sufficient=sum(least<=p for p in best)
                assert 0<=sufficient<=len(best)
                a,b=len(least),len(ref)
                if k<=b:
                    assert len(best)==comb(b,k)
                    assert sufficient==(comb(b-a,k-a)if k>=a else 0)
                else:
                    assert len(best)==sufficient==comb(len(catalog)-b,k-b)
                mixed=0<sufficient<len(best)
                assert mixed==(a<=k<b)
                yield dict(id=i,source=r["source"],reference=t,budget=k,target=a,reference_size=b,
                    max_f1=maximum,maximizers=len(best),sufficient=sufficient,mixed=int(mixed))

def run():
    target=labels()
    with ZipFile(ROOT/"output/Classic400-v5.0-controller-local.zip")as z:
        for r in map(json.loads,z.read("audit/reductions.jsonl").splitlines()):
            assert all(set(target[r["id"]][k])==set(r[k])for k in ("kept","named"))
    ids=sorted(target)
    ops=defaultdict(list)
    for j,i in enumerate(ids):ops[target[i]["family"]].append(j)
    assert len(ops)==30 and len(ids)==400
    boot=np.random.default_rng(71533).integers(30,size=(10000,30))
    answers={(r["id"],r["mode"],r["reader"],r["arm"]):r for r in load("masked/per-request")}
    contrasts=[]
    comparisons=[]
    for version in ("4.6","5.0"):
        seq=list(proposals(version))
        choices=dict(seq)
        assert len(seq)==len(choices)==3600
        for b in ("3","blind","k"):
            sets={a:[choices[i,a,b]for i in ids]for a in LABELS}
            if b=="3":assert all(len(p)==3 for group in sets.values()for p in group)
            if version=="4.6":
                for i in ids:
                    for a in LABELS:
                        p=choices[i,a,b]
                        row=answers[i,"fill","a",a+"-"+b]
                        assert len(p)==float(row["tables"]) and int(set(target[i]["kept"])<=p)==float(row["cover"])
            for t in LABELS:
                y=[set(target[i][t])for i in ids]
                values={a:np.array([f1(g,h)for g,h in zip(y,sets[a])])for a in LABELS}
                for a in ("named","declared"):
                    key=dict(version=version,budget=b,other=a,reference=t)
                    x,z=values["kept"],values[a]
                    fun=lambda r:np.array([fmean(r[idx])for _,idx in sorted(ops.items())])
                    s,v=fun(x),fun(z)
                    delta=(s-v)[boot].mean(axis=1)
                    lo,hi=np.quantile(delta,[.025,.975])
                    signs=np.sign(x-z)
                    contrasts.append(dict(**key,least_macro=s.mean(),other_macro=v.mean(),delta=(s-v).mean(),
                        lo=lo,hi=hi,least=x.mean(),base=z.mean(),wins=sum(signs>0),ties=sum(signs==0),losses=sum(signs<0)))
                    if version!="4.6":continue
                    for resp in ("a","b"):
                        for mode in ("fill","empty"):
                            def ans(i,label):return int(answers[i,mode,resp,label+"-"+b]["success"])
                            d=np.array([ans(i,"kept")-ans(i,a)for i in ids])
                            comparisons.append(dict(**key,reader=resp,mode=mode,more=sum(d>0),less=sum(d<0),
                                agree=sum(d*signs>0),oppose=sum(d*signs<0),neutral=sum((d!=0)&(signs==0)),
                                uninformative=sum(d==0)))
    out=ROOT/"results/reading50"
    save(out/"maximizers.csv",list(ceilings(target)))
    save(out/"references.csv",contrasts)
    save(out/"concordance.csv",comparisons)
    for v in contrasts:
        if v["budget"]=="3":
            print(v["version"],v["other"],v["reference"],
                *(round(100*v[k],2)for k in ("least_macro","other_macro","delta","lo","hi")))
if __name__=="__main__":
    assert __debug__
    run()
