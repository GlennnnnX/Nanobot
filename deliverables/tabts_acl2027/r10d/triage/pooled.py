"""Score retrieval when the source catalog is given or all 26 identifiers compete."""
from collections import defaultdict
from hashlib import sha256
from itertools import combinations
from math import exp
from statistics import fmean
from zipfile import ZipFile
import json
from .cross_catalog import core,read
from .design import bm25,FIXED,ROOT
from .readers import save
from masked.rank_metrics import by,f1,rate

OUT=ROOT/"results/pooled"
METRICS=("named","least","cover","exact","origin","foreign","saturated","expanded")

def sigmoid(x):return 1/(1+exp(-x))

def links(columns,allowed):
    # Exact inner product over normalized names. Top ten selected before origin exclusion.
    indices=[i for i,(t,c) in enumerate(columns) if t in allowed]
    cosine,affinity={},defaultdict(float)
    for r in read(OUT/"columns.csv"):
        i,j=int(r["i"]),int(r["j"])
        cosine[i,j]=cosine[j,i]=float(r["cosine"])
        t,u=columns[i][0],columns[j][0]
        assert bool(r["logit"])==(t!=u)
        if t!=u:
            v=sigmoid(float(r["logit"]))
            affinity[t,u]=affinity[u,t]=max(affinity[t,u],v)
    assert len(cosine)==len(columns)**2
    neighbors=defaultdict(list)
    for i in indices:
        for j in sorted(indices,key=lambda j:-cosine[i,j])[:10]:
            if cosine[i,j]>=.7:
                neighbors[columns[i][0]].append((columns[j][0],round(cosine[i,j],4)))
    return neighbors,affinity

def rerank(initial,neighbors,affinity,logits,tie):
    def order(rows):return sorted(rows,key=lambda x:-x[1])
    candidates=[]
    for t in initial:
        candidates.extend(order(x for x in neighbors[t] if x[0] not in initial)[:5])
    extra=list(dict.fromkeys(u for u,v in order(candidates)))[:3]
    joined=initial+extra
    def sort(pool,scores):
        return sorted(pool,key=lambda t:(-round(scores[t],12),tie[t]))
    joint={}
    for t in joined:
        top=sorted((affinity[t,u] for u in joined if t!=u),reverse=True)[:4]
        value=sum(x*exp(x) for x in top)/sum(exp(x) for x in top)/len(top)
        joint[t]=sigmoid(logits[t])*value
    return dict(prune=sort(initial,logits),expand=sort(joined,logits),joint=sort(joined,joint)),len(extra)

def generate():
    with ZipFile(ROOT/"output/Classic400-v5.0-selection-local.zip") as z:
        schema=json.loads(z.read("schema.json"))
        questions=list(map(json.loads,z.read("requests.jsonl").splitlines()))
    catalog={t:db for db,items in schema.items() for t in items}
    columns=[(t,x.split()[0]) for db in schema.values() for t,v in db.items() for x in v.split(", ")]
    assert len(catalog)==26 and len(columns)==76
    docs=[(t+" "+" ".join(x.split()[0] for x in schema[s][t].split(", "))).replace("_"," ") for t,s in catalog.items()]
    tie={t:sha256(f"fixed-232/{db}/{t}".encode()).hexdigest() for t,db in catalog.items()}
    features=read(OUT/"questions.csv")
    assert [(x["id"],x["table"]) for x in features]==[(q["id"],t) for q in questions for t in catalog]
    pooled=defaultdict(lambda:defaultdict(dict))
    for r in features:
        for m in FIXED[1:]:pooled[r["id"]][m][r["table"]]=float(r[m])
    for q,values in zip(questions,bm25(docs,[q["prompt"] for q in questions]),strict=True):
        pooled[q["id"]]["bm25"]=dict(zip(catalog,values,strict=True))
    full=links(columns,catalog)
    changes=[]
    rows=[]
    for db,block in core():
        tables=list(map(str,block["tables"]))
        assert tables==list(schema[db])
        local=links(columns,tables)
        for j,uid in enumerate(map(str,block["keys"])):
            sql=str(block["sql_group"][j])
            k,u=({t for t,v in zip(tables,block[key][j]) if v} for key in ("kept","named"))
            assert k<=u<=set(tables)
            previous={m:dict(zip(tables,map(float,scores),strict=True))
                      for m,scores in zip(FIXED,block["scores"][j].T,strict=True)}
            def sortedby(pool,scores):
                return sorted(pool,key=lambda t:(-round(scores[t],12),tie[t]))
            for m in FIXED:
                first=sortedby(tables,previous[m])
                second=sortedby(tables,pooled[uid][m])
                changes.append(dict(id=uid,method=m,changed=int(first!=second),
                          set3=int(set(first[:3])!=set(second[:3]))))
            for scope,allowed,features,structure in (("local",tables,previous,local),
                                                    ("union",catalog,pooled[uid],full)):
                orders={m:sortedby(allowed,features[m]) for m in FIXED}
                extra,n=rerank(orders["bge"][:5],*structure,features["cross"],tie)
                orders.update(extra)
                for m,order in orders.items():
                    for b in range(1,6):
                        picked=set(order[:b])
                        assert len(picked)==min(b,len(allowed))
                        rows.append(dict(id=uid,source=db,sql=sql,scope=scope,method=m,b=b,
                            selected=" ".join(sorted(picked)),named=f1(picked,u),least=f1(picked,k),
                            cover=int(k<=picked),exact=int(k==picked),origin=len(set(tables)&picked)/len(picked),
                            foreign=int(not picked<=set(tables)),saturated=int(picked==set(allowed)),
                            expanded=n if m in ("expand","joint") else 0))
    assert len(rows)==28000
    return changes,rows

def main():
    changes,rows=generate()
    stats=[]
    pairs=[]
    for (scope,b),samples in by(rows,"scope","b").items():
        systems={}
        for (method,),g in by(samples,"method").items():
            assert len(g)==len({x["id"] for x in g})==400 and len(by(g,"sql"))==383
            systems[method]=stats_row=dict(scope=scope,b=b,method=method,
                         **{k:rate(g,k,"sql") for k in METRICS})
            stats.append(stats_row)
        for a,c in combinations(systems,2):
            gaps={k:systems[a][k]-systems[c][k] for k in ("named","least","cover")}
            signs=[0 if abs(gaps[k])<1e-12 else (1 if gaps[k]>0 else -1) for k in ("named","least")]
            pairs.append(dict(scope=scope,b=b,left=a,right=c,**gaps,reversed=int(signs[0]*signs[1]==-1)))
    for v in read(ROOT/"results/ranking/systems.csv"):
        if v["edition"]=="5.0" and v["unit"]=="sql" and v["subset"]=="all":
            r,=[x for x in stats if x["method"]==v["model"] and x["scope"]=="local" and x["b"]==int(v["slots"])]
            assert all(abs(float(v[k])-r[k])<1e-12 for k in ("named","least","cover"))
    for name,data in (("orders",changes),("selection",rows),("systems",stats),("pairs",pairs)):
        save(OUT/(name+".csv"),data)
    print("scored",len(rows),len(stats),len(pairs))

if __name__=="__main__":main()
