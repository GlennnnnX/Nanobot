"""Measure changes under assignment and semantics-preserving layout swaps."""
from collections import Counter,defaultdict
from .position import NAMES,LOOKUPS,OUT,sessions,cases
from .score import decode
from .reading import save

def response(kind,x,raw):
    if raw["finish"]!="stop":return -1
    t=raw["submitted"].strip()
    if kind=="date":return {"true":1,"false":0}.get(t,-1)
    labels=NAMES[x["alias"]]if kind in ("doc","header")else LOOKUPS[x["source"]][1:]
    val,flag=decode(t,labels)
    if flag!="submitted"or len(val)!=1:return -1
    return labels.index(next(iter(val)))

def join():
    info=list(cases())
    assert len(info)==1536
    answers={}
    calls=[]
    for job,r in sessions():
        check=set()
        for kind,i,*j in job["positions"]:
            x=info[i]
            target=x["target"]
            truth=dict(doc=target,header=target,date=x["early"],direct=target^x["binding"],extract=j[0]if j else None)[kind]
            arg=(kind,i,*j)
            assert arg not in answers
            val=answers[arg]=response(kind,x,r)
            check.add((kind,truth,val,x["version"]))
        (kind,gold,value,version),=check
        calls.append(dict(uid=job["uid"],version=version,kind=kind,uses=len(job["positions"]),gold=gold,
                          value=value,correct=int(value==gold),valid=int(value!=-1),tokens=r["usage"]["total_tokens"]))
    assert len(calls)==3296 and len(answers)==6*1536
    save("position-jobs",calls)
    for i,x in enumerate(info):
        def extract(name):
            return answers["extract",i,name^x["binding"]]if name!=-1 else -1
        date=answers["date",i]
        gold=x["target"]^x["binding"]
        y=answers["direct",i]
        pred=dict(direct=y,
                  doc=extract(answers["doc",i]),header=extract(answers["header",i]),
                  date=extract(x["route"]^(1-date))if date!=-1 else -1,oracle=extract(x["target"]))
        first=x["binding"]^x["body"]
        fields={k:v for k,v in x.items()if k not in ("part","doc","header","target")}
        yield dict(index=i,**fields,gold=gold,**pred,first=int(y==first),name=int(y==x["binding"]),
                   doc_hit=int(answers["doc",i]==x["target"]),header_hit=int(answers["header",i]==x["target"]),
                   date_hit=int(date==x["early"]),first_correct=int(first==gold))

def rates(rows):
    keys=("version","source","cutoff","day","alias","body","heading","binding","route")
    panel={tuple(r[k]for k in keys):r for r in rows}
    assert len(panel)==len(rows)
    for version in (0,1):
        cut=[r for r in rows if r["version"]==version]
        for group in ("all","alias","body","heading","source","phase"):
            for condition in sorted({x.get(group,"all")for x in cut}):
                sub=[x for x in cut if x.get(group,"all")==condition]
                for method in ("direct","doc","header","date","oracle"):
                    res=dict(version=version,group=group,value=condition,method=method,n=len(sub),
                             valid=sum(x[method]!=-1 for x in sub),correct=sum(x[method]==x["gold"]for x in sub))
                    for k in ("first","name","doc_hit","header_hit","date_hit","first_correct"):
                        res[k]=sum(x[k]for x in sub)
                    for flip in ("body","heading","binding","route"):
                        other=[panel[tuple(1-x[k]if k==flip else x[k]for k in keys)]for x in sub]
                        assert all((r["gold"]==x["gold"])==(flip in ("body","heading"))for r,x in zip(sub,other))
                        res[flip+"_changed"]=sum(x[method]!=y[method]and min(x[method],y[method])>=0 for x,y in zip(sub,other))
                        res[flip+"_both"]=sum(x[method]==x["gold"]and y[method]==y["gold"]for x,y in zip(sub,other))
                    # Marginal slices use their own denominators. Count only complete sets.
                    for n in (4,16):
                        blocks=defaultdict(list)
                        for x in sub:blocks[tuple(x[k]for k in keys[:7 if n==4 else 5])].append(x[method]==x["gold"])
                        b=[g for g in blocks.values()if len(g)==n]
                        res["sets"+str(n)]=len(b)
                        res["pass"+str(n)]=sum(all(g)for g in b)
                    yield res

if __name__=="__main__":
    data=list(join())
    old=[r for r in data if not any(r[k]for k in ("version","body","heading","alias"))]
    assert len(old)==96 and sum(r["first"]for r in old)==95 and sum(r["direct"]==r["gold"]for r in old)==49
    save("position-cells",data)
    results=list(rates(data))
    save("position-rates",results)
    for r in results:
        if r["group"]=="all":
            print(*(r[k]for k in ("version","method","n","valid","correct","first","name","body_changed","route_changed","pass4","pass16")))
