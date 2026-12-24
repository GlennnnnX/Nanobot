"""Score selector proposals against every population, never revealing seed identifiers."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import fmean
import csv,json,sys
import numpy as np
from classic.t4.loggrade import score_log
from classic.t4.dispatch import tasks,reply
from .design import lexical
from .predict import read,fit
from .follow import stratify
from .folds import inventory

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"results/triage/utility"
SPACE=ROOT/"results/universe"
STATS="exact coverage f1 cost capacity available oracle shortfall lost invalid abstained".split()
UNITS=("family","source","id","sql_group","answer_group")
RUN=("fold","method","train","budget")

def load(p):
    with p.open()as h:return list(csv.DictReader(h))

def write(name,items):
    with (OUT/(name+".csv")).open("w")as f:
        w=csv.DictWriter(f,items[0].keys(),lineterminator="\n")
        w.writeheader()
        w.writerows(items)

def controls():
    for src,b,_,prompts in inventory():
        for f in sorted(set(b["family"])):
            train=b["family"]!=f
            ids,back=stratify(b["sql_group"][train],[b["declared"][train],b["kept"][train]])
            grouped=defaultdict(list)
            keys=b["declared"][train][ids]
            for j,row in enumerate(keys):grouped[tuple(row)].append(j)
            k=b["kept"][train][ids]
            label=np.array([k[grouped[tuple(d)]].mean(axis=0)for d in keys])
            gram=lexical(prompts,train,b["weights"])
            weights=fit(train,np.eye(len(train)),b["weights"],gram)[:,train]
            for name,y in (("conditional",label),("majority",label>=.5)):
                for i,v in zip(b["keys"][~train],weights@y[back],strict=True):
                    ts=list(b["tables"])
                    order=sorted(ts,key=lambda t:(-round(v[ts.index(t)],12),sha256(f"fixed-232/{src}/{t}".encode()).hexdigest()))
                    yield i,name,order,{t for t,score in zip(ts,v)if score>=.5}

def proposals(gold):
    for r in load(OUT.parent/"predictions.csv"):
        key=tuple(r[c]for c in RUN)
        i=r["id"]
        yield i,key,set(r["chosen"].split()),"submitted"
        if r["budget"]=="k":
            for b in range(1,7):yield i,(*key[:3],str(b)),set(r["rank"].split()[:b]),"submitted"
    for i,t,rank,pred in controls():
        for rule,choice in [("k",set(rank[:len(gold[i])])),("blind",pred)]:
            yield i,("family","lex",t,rule),choice,"submitted"
    for src,b in read().items():
        for i in b["keys"]:
            yield i,("fixed","all","none","blind"),set(b["tables"]),"submitted"
            yield i,("fixed","empty","none","blind"),set(),"submitted"

def instruction(file):
    data=list(map(json.loads,file.read_text().splitlines()))
    report,status=score_log(data,"selection")
    (OUT/"instruction.json").write_text(json.dumps(report,indent=2)+"\n")
    by={r["id"]:r["raw"]for r in data}
    for i,p in tasks(ROOT,"selection"):
        row,s=reply(i,p,by[i])
        assert s==status[i]
        yield i,("fixed","qwen3","none","blind"),set(row["tables"]or []),s

def build(log):
    meta={r["id"]:{k:r[k]for k in UNITS}for r in load(ROOT/"inventory.csv")}
    gold={r["id"]:set(r["kept"])for r in map(json.loads,(ROOT/"audit/reductions.jsonl").read_text().splitlines())}
    ceiling={(r["id"],r["tables"]):int(r["correct"])/int(r["states"])for r in load(SPACE/"joint-options.csv")}
    best={(r["id"],int(r["b"])):int(r["fixed"])/int(r["states"])for r in load(SPACE/"joint-curves.csv")}
    out=[]
    def add(i,key,choice,status):
        target=gold[i]
        cover=target<=choice
        n=len(choice)
        available=ceiling[i," ".join(sorted(choice))]
        capacity=available*int(status=="submitted")
        oracle=best[i,n]
        assert 0<=capacity<=available<=oracle<=1 and available>=int(cover)
        return dict(**meta[i],**dict(zip(RUN,key)),chosen=" ".join(sorted(choice)),exact=int(choice==target),coverage=int(cover),
                    f1=2*len(target&choice)/(len(target)+n),cost=n,capacity=capacity,available=available,oracle=oracle,
                    shortfall=oracle-capacity,lost=1-capacity,invalid=int(status=="invalid"),abstained=int(status=="abstain"))
    for i,key,choice,status in proposals(gold):out.append(add(i,key,choice,status))
    if log:
        for i,key,choice,s in instruction(log):out.append(add(i,key,choice,s))
    groups=defaultdict(list)
    for r in out:groups[tuple(r[k]for k in RUN)].append(r)
    assert all(len({x["id"]for x in part})==len(part)==400 for part in groups.values())
    # A uniform choice at the supplied size k, integrated exactly.
    sampled=defaultdict(list)
    for i,v in ceiling:
        if len(v.split())==len(gold[i]):
            sampled[i].append(add(i,("fixed","random","none","k"),set(v.split()),"submitted"))
    for i,options in sampled.items():
        key=("fixed","random","none","k")
        r=dict(options[0],chosen="expectation")
        r.update({k:fmean(x[k]for x in options)for k in STATS})
        groups[key].append(r)
        out.append(r)
    assert len(groups["fixed","random","none","k"])==400
    return out,groups

def summarize(rows,unit):
    parts=defaultdict(list)
    for r in rows:parts[r[unit]].append(r)
    return {g:np.array([fmean(x[k]for x in v)for k in STATS])for g,v in sorted(parts.items())}

def analyze(log=None):
    OUT.mkdir(parents=True,exist_ok=True)
    rows,groups=build(log)
    write("per-request",rows)
    summary=[]
    differences=[]
    sensitivity=[]
    rng=np.random.default_rng(40327)
    draws={u:rng.integers(n,size=(10000,n))for u,n in (("family",30),("sql_group",383),("answer_group",341))}
    for key,items in sorted(groups.items()):
        for unit in UNITS:
            parts=summarize(items,unit)
            v=np.stack(list(parts.values()))
            summary.append(dict(**dict(zip(RUN,key)),unit=unit,groups=len(parts),**dict(zip(STATS,v.mean(0)))))
            fold,m,t,b=key
            if unit=="source"and b in ("blind","k"):
                for excluded in parts:
                    reduced=summarize([x for x in items if x["source"]!=excluded],"family")
                    values=np.stack(list(reduced.values())).mean(0)
                    sensitivity.append(dict(**dict(zip(RUN,key)),omit=excluded,families=len(reduced),**dict(zip(STATS,values))))
            if t!="kept"or b not in ("blind","k")or unit not in draws:continue
            for base in ("named","declared","majority","conditional"):
                other=(fold,m,base,b)
                if other not in groups:continue
                ref=summarize(groups[other],unit)
                assert parts.keys()==ref.keys()
                change=np.stack([vec-ref[k]for k,vec in parts.items()])
                for j,field in enumerate(STATS[:7]):
                    d=change[:,j]
                    lo,hi=np.percentile(d[draws[unit]].mean(1),[2.5,97.5])
                    differences.append(dict(fold=fold,method=m,budget=b,unit=unit,groups=len(d),base=base,metric=field,
                        delta=d.mean(),lo=lo,hi=hi,up=sum(d>1e-10),down=sum(d< -1e-10)))
    write("means",summary)
    write("omit",sensitivity)
    write("delta",differences)
    for r in summary:
        if r["unit"]=="family"and r["method"]in ("lex","qwen3","random","all")and r["budget"]in ("k","blind"):
            print(*(r[k]for k in RUN),*(round(r[k],4)for k in ("exact","coverage","cost","capacity","oracle","shortfall")))

if __name__=="__main__":
    analyze(Path(sys.argv[1])if len(sys.argv)>1 else None)
