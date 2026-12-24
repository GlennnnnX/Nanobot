"""Transfer the same rank-and-key regression across collections and withheld databases."""
from collections import Counter,defaultdict
from hashlib import sha256
import csv
from statistics import fmean
import numpy as np
from .design import ROOT,FIXED
from .predict import leave_domain,SCHEMAS
from .readers import save

TARGETS=("named","kept")
OUT=ROOT/"results/cross_catalog"
def groups(rows,key):
    out=defaultdict(list)
    for r in rows:out[r[key]].append(r)
    return out

def read(path):
    with path.open()as f:return list(csv.DictReader(f))

def external(file="features.csv"):
    features=groups(read(OUT/file),"id")
    labels=groups(read(ROOT/"results/nativejoins/catalog.csv"),"db")
    assert len(features)==324 and len(labels)==96
    for db,rows in labels.items():
        inputs=[features[r["id"]]for r in rows]
        tables=[r["table"]for r in inputs[0]]
        flags=lambda row:[int(row[k])for k in ("parent","child","both")]
        for r,items in zip(rows,inputs):
            assert all(x["db"]==db for x in items)
            assert list(map(flags,items))==list(map(flags,inputs[0]))
            assert [x["table"]for x in items]==tables and len(tables)==int(r["total"])
        score=np.array([[[float(y[k])for k in FIXED]for y in v]for v in inputs])
        targets={k:np.array([[int(t in r[k].split())for t in tables]for r in rows])for k in TARGETS}
        yield db,dict(keys=[r["id"]for r in rows],tables=tables,flags=np.array(list(map(flags,inputs[0]))),
                      scores=score,sql_group=[r["sql"]for r in rows],**targets)

def core():
    base=ROOT/"work.nosync/triage/revision50/results/triage"
    for s in SCHEMAS:
        with np.load(base/(s+".npz"),allow_pickle=False)as f:
            yield s,{k:f[k]for k in ("keys","tables","flags","scores","sql_group",*TARGETS)}

def matrix(pairs):
    data=dict(pairs)
    for x in data.values():
        counts=Counter(x["sql_group"])
        x["weights"]=np.array([1/counts[h]for h in x["sql_group"]])
    return data

def signals(target,train):
    assert not train.keys()&target.keys()
    for db,x in target.items():
        yield db,"all",None
        yield db,"none",None
        for j,k in enumerate(FIXED):yield db,k,x["scores"][:,:,j]
        if not train:continue
        for mode,base in (("within",target),("across",train)):
            for label in TARGETS:
                yield db,mode+"-"+label,leave_domain({**base,db:x},db,label)

def predict(group,target,train):
    for db,system,score in signals(target,train):
        x=target[db]
        tables=list(x["tables"])
        for j,i in enumerate(x["keys"]):
            named,kept=[{t for t,v in zip(tables,x[k][j])if v}for k in TARGETS]
            assert kept<=named
            if score is None:arms={"blind":set(tables)if system=="all"else set()}
            else:
                order=sorted(tables,key=lambda t:(-round(score[j,tables.index(t)],12),
                             sha256(f"fixed-232/{db}/{t}".encode()).hexdigest()))
                arms={"k":set(order[:len(kept)])}
                if system not in FIXED:arms["blind"]={t for t,v in zip(tables,score[j])if v>=.5}
            for budget,p in arms.items():
                r=dict(source=group,db=db,id=i,sql=x["sql_group"][j],diff=int(named!=kept),system=system,
                       budget=budget,size=len(p),pred=" ".join(sorted(p)))
                for k,t in zip(TARGETS,(named,kept)):
                    r[k+"_exact"]=int(t==p)
                    r[k+"_cover"]=int(t<=p)
                    r[k+"_f1"]=2*len(t&p)/(len(t)+len(p))if p or t else 1.
                yield r

def report(rows):
    metrics=("size","kept_exact","kept_cover","kept_f1","named_exact","named_cover","named_f1")
    for subset in ("all","diff","same","pairs"):
        bydb=defaultdict(list)
        for db,items in groups(rows,"db").items():
            for _,block in groups(items,"sql").items():
                if subset=="diff"and not block[0]["diff"]or subset=="same"and block[0]["diff"]:continue
                if subset=="pairs"and len(block)!=2:continue
                bydb[db].append(block)
        values=[b for v in bydb.values()for b in v]
        inputs=[r for b in values for r in b]
        if not values:continue
        base={k:rows[0][k]for k in ("source","system","budget")}
        micro={k:sum(r[k]for r in inputs)for k in metrics if not k.endswith("f1")}
        macro={k:fmean(fmean(fmean(r[k]for r in b)for b in v)for v in bydb.values())for k in metrics}
        yield dict(**base,subset=subset,dbs=len(bydb),programs=len(values),questions=len(inputs),
                   varies=sum(len({r["pred"]for r in v})>1 for v in values),
                   all_exact=sum(all(r["kept_exact"]for r in v)for v in values),**micro,
                   **{"macro_"+k:v for k,v in macro.items()})

def run():
    src,ext=matrix(core()),matrix(external())
    all_rows=[]
    summary=[]
    for collection,a,b in (("spider",ext,src),("core",src,ext)):
        batch=list(predict(collection,a,b))
        all_rows+=batch
        for seq in groups(batch,"system").values():
            for g in groups(seq,"budget").values():summary.extend(report(g))
    assert len(all_rows)==(400+324)*14
    save(OUT/"proposals.csv",all_rows)
    save(OUT/"summary.csv",summary)
    for r in summary:
        if r["subset"]=="all"and r["budget"]=="blind":
            print(r["source"],r["system"],r["kept_exact"],r["kept_cover"],round(r["macro_kept_exact"],3))

if __name__=="__main__":run()
