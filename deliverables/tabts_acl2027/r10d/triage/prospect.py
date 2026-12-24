"""Black-box supervision under equal output budgets. See prospect.md for the fixed protocol."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import csv,json,sys
import numpy as np
from .predict import read,fit
from classic.universe.functions import alphabet,save

DRAWS=256
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"results/triage/prospect"
METRICS=("exact","coverage","cost","capacity","exact_k","capacity_k","observed","recovered","spurious")

def sample(rng,m,n,kind):
    shape=(DRAWS,n)
    if kind=="uniform":
        return rng.random((*shape,1<<m)).argsort(axis=2)[:,:,:m+1]
    start=rng.integers(1<<m,size=(*shape,1))
    if kind=="star":
        moves=1<<np.arange(m)
    elif kind=="path":
        moves=np.bitwise_or.accumulate(1<<rng.random((*shape,m)).argsort(axis=2),axis=2)
    else:raise ValueError(kind)
    return np.concatenate([start,start^moves],axis=2)

def labels(values,sample,m):
    # Missing means no pair was exposed, including pairs on unneeded axes.
    r,n,h=sample.shape
    assert n==len(values)and h==m+1
    mask=np.zeros((r,n,1<<m),bool)
    np.put_along_axis(mask,sample,True,axis=2)
    assert (mask.sum(2)==h).all()
    out=np.zeros((r,n,m),dtype=np.int8)
    for j in range(m):
        a=np.array([v for v in range(1<<m)if not v>>j&1])
        b=a|(1<<j)
        pair=mask[:,:,a]&mask[:,:,b]
        hit=pair&(values[:,a]!=values[:,b])
        out[:,:,j]=np.where(pair.any(2),hit.any(2),-1)
    return out

def partial(train,y,w,gram):
    # Variable subsets of independent observations, unpenalized intercept.
    seen=(y>=0)&train
    test=np.flatnonzero(~train)
    p=np.full((len(y),len(test)),.5)
    sizes=seen.sum(1)
    for size in np.unique(sizes):
        if not size:continue
        draws=np.flatnonzero(sizes==size)
        i=np.nonzero(seen[draws])[1].reshape(-1,size)
        a=np.ones((len(i),size+1,size+1))
        a[:,-1,-1]=0
        a[:,:size,:size]=gram[i[:,:,None],i[:,None,:]]
        d=np.arange(size)
        a[:,d,d]+=.1/w[i]
        rhs=np.zeros((len(i),size+1,1))
        rhs[:,:size,0]=y[draws[:,None],i]
        sol=np.linalg.solve(a,rhs)
        p[draws]=(gram[test[None,:,None],i[:,None,:]]@sol[:,:size,:])[:,:,0]+sol[:,-1,:]
    return p

def estimate(b,weak):
    scores=np.full(weak.shape,np.nan)
    for fam in sorted(set(b["family"])):
        train=b["family"]!=fam
        gram=b["lex_"+fam]
        matrix=fit(train,np.eye(len(train)),b["weights"],gram)[:,train]
        scores[:,~train]=matrix@weak[:,train].astype(float)
        for j in range(weak.shape[2]):
            col=weak[:,:,j]
            if not (col[:,train]<0).any():continue
            empty=(col[:,train]<0).all(1)
            if ((col[:,train]<0).any(1)==empty).all():
                scores[:,:,j][np.ix_(empty,~train)]=.5
            else:
                scores[:,~train,j]=partial(train,col,b["weights"],gram)
    assert np.isfinite(scores).all()
    return scores

def evaluate(src,b,scores,weak,capacity):
    t=list(b["tables"])
    n=len(b["keys"])
    pref=sorted(range(len(t)),key=lambda j:sha256(f"fixed-232/{src}/{t[j]}".encode()).hexdigest())
    order=np.array(pref)[np.argsort(-np.round(scores[:,:,pref],12),kind="stable",axis=2)]
    target=b["kept"].astype(bool)
    k=target.sum(1)
    top=np.argsort(order,axis=2)<k[None,:,None]
    guess=scores>=.5
    def ceiling(x):
        return capacity[np.arange(n),x@(1<<np.arange(len(t)))]
    return np.stack([(guess==target).all(2),(guess|~target).all(2),guess.sum(2),ceiling(guess),
                     (top==target).all(2),ceiling(top),(weak>=0).mean(2),
                     ((weak==1)&target).sum(2)/k,((weak==1)&~target).sum(2)],axis=2)

def capacity(b,options):
    t=list(b["tables"])
    names=[" ".join(sorted(s for j,s in enumerate(t)if mask>>j&1))for mask in range(1<<len(t))]
    return np.array([[options[i,key]for key in names]for i in b["keys"]])

def arms(src,b,p,static,rng):
    t=list(b["tables"])
    m=len(t)
    assert set(t)==set(p["tables"])and p["seed"]==7237 and not p.get("problems")
    # Reindex vertices in the selector's column order.
    index=[sum(1<<p["tables"].index(s)for j,s in enumerate(t)if v>>j&1)for v in range(1<<m)]
    values=np.array([alphabet(p["answers"][i])for i in b["keys"]])[:,index]
    assert values.shape==(len(b["keys"]),1<<m)
    for j,(i,y)in enumerate(zip(b["keys"],values)):
        for h in np.flatnonzero(b["sql_group"]==b["sql_group"][j]):
            assert (values[h]==y).all(),i
    full=np.array([(values!=values[:,np.arange(1<<m)^(1<<j)]).any(1)for j in range(m)]).T
    retained=np.array([[int(s in static[i])for s in t]if i in static else row
                      for i,row in zip(b["keys"],b["named"],strict=True)])
    for name,d in [("full",full),("static",retained),*((k,b[k])for k in ("named","kept","declared"))]:
        yield name,d[None].astype(np.int8)
    groups,back=np.unique(b["sql_group"],return_inverse=True)
    for pool in ("shared","independent"):
        ids=back if pool=="independent"else np.zeros_like(back)
        for method in ("star","path","uniform"):
            choices=sample(rng,m,max(ids)+1,method)[:,ids]
            y=labels(values,choices,m)
            assert (y<=full).all()
            if method!="uniform":assert (y>=0).all()
            yield pool+"-"+method,y
    # No parity subset contains any edge, irrespective of the draw.
    yield "parity",np.full((1,*full.shape),-1,dtype=np.int8)

def tests():
    rng=np.random.default_rng(289)
    x=rng.normal(size=(21,13))
    gram=x@x.T
    w=rng.uniform(.1,1,len(x))
    y=rng.integers(-1,2,size=(43,len(x)))
    y[0]=-1
    test=np.arange(len(x))%4==0
    actual=partial(~test,y,w,gram)
    for z,guess in zip(y,actual):
        mask=(z>=0)&~test
        if not mask.any():assert (guess==.5).all()
        else:
            pred=fit(mask,z.astype(float),w,gram)
            assert np.allclose(guess,pred[test[~mask]],atol=1e-10)
    for m in range(3,7):
        values=rng.integers(0,3,(4,1<<m))
        for method in ("star","path","uniform"):
            selected=sample(rng,m,4,method)
            y=labels(values,selected,m)
            for r,h in enumerate(selected):
                for i,row in enumerate(h):
                    for j in range(m):
                        hits=[values[i,v]!=values[i,v^(1<<j)]for v in row if (v^(1<<j))in row]
                        assert y[r,i,j]==(int(any(hits))if hits else -1)

def readcsv(path):
    with path.open()as f:return list(csv.DictReader(f))

def collect(data,folder):
    static={r["id"]:set(r["retained"].split())for r in readcsv(ROOT/"triage/static.csv")}
    options={(r["id"],r["tables"]):int(r["correct"])/int(r["states"])for r in readcsv(ROOT/"results/universe/joint-options.csv")}
    scores=defaultdict(list)
    rng=np.random.default_rng(21901)
    for src,b in data.items():
        p=json.loads((folder/f"7237-{src}.json").read_text())
        grid=capacity(b,options)
        for pattern,weak in arms(src,b,p,static,rng):
            variants=[("",weak)]
            if pattern.endswith("uniform")or pattern=="parity":
                variants.extend([("-zero",np.maximum(weak,0)),("-named",np.where(weak<0,b["named"],weak))])
            for suffix,y in variants:
                a=estimate(b,y)
                scores[pattern+suffix].append(evaluate(src,b,a,weak,grid))
        print(src,"done",flush=True)
    return {label:np.concatenate(rows,axis=1)for label,rows in scores.items()}

def analyze(data,scores):
    OUT.mkdir(exist_ok=True,parents=True)
    meta={u:np.concatenate([b[u]for b in data.values()])for u in ("keys","family","sql_group","answer_group")}
    meta["source"]=np.concatenate([np.repeat(src,len(b["keys"]))for src,b in data.items()])
    meta["id"]=meta.pop("keys")
    assert len(set(meta["id"]))==400
    # Independent pipeline check against the existing deterministic comparisons.
    reference=readcsv(ROOT/"results/triage/utility/per-request.csv")
    for base in ("named","kept","declared"):
        target={(r["id"],r["budget"]):r for r in reference if r["method"]=="lex"and r["train"]==base}
        for i,key in enumerate(meta["id"]):
            for j,field in enumerate(METRICS[:6]):
                budget="k"if field.endswith("_k")else "blind"
                assert abs(scores[base][0,i,j]-float(target[key,budget][field.removesuffix("_k")]))<1e-10,(base,key,field)
    means=[]
    diffs=[]
    groups=[]
    rng=np.random.default_rng(52536)
    for unit,ids in meta.items():
        values=np.unique(ids)
        matrix=(values[:,None]==ids).astype(float)
        matrix/=matrix.sum(1,keepdims=True)
        macro={}
        for pattern,x in scores.items():
            distributions=matrix@x
            avg=distributions.mean(1)
            macro[pattern]=distributions
            for j,name in enumerate(METRICS):
                d=avg[:,j]
                lo,hi=np.percentile(d,[2.5,97.5])
                means.append(dict(policy=pattern,unit=unit,n=len(values),metric=name,mean=d.mean(),
                                  design_low=lo,design_high=hi,replicates=len(d)))
            if unit in ("source","family","id"):
                for label,row in zip(values,distributions.mean(0)):
                    groups.append(dict(policy=pattern,unit=unit,key=label,**dict(zip(METRICS,row))))
        if unit not in ("family","sql_group","answer_group"):continue
        indices=rng.integers(len(values),size=(10000,len(values)))
        comparisons=[(f"{pool}-{kind}",ref)for pool in ("shared","independent")for kind in ("star","path","uniform")
                     for ref in ("full","static","kept","declared","named")]
        comparisons.extend((f"{pool}-{kind}",f"{pool}-{ref}")for pool in ("shared","independent")
                           for kind,ref in (("star","uniform"),("path","uniform"),("star","path"),
                                            ("star","uniform-zero"),("star","uniform-named")))
        comparisons+=[(f"independent-{s}",f"shared-{s}")for s in ("star","path","uniform")]
        for study,ref in comparisons:
            delta=macro[study]-macro[ref]
            by_group=delta.mean(0)
            by_draw=delta.mean(1)
            for j,name in enumerate(METRICS[:6]):
                d=by_group[:,j]
                lo,hi=np.percentile(d[indices].mean(axis=1),[2.5,97.5])
                left,right=np.percentile(by_draw[:,j],[2.5,97.5])
                diffs.append(dict(policy=study,baseline=ref,unit=unit,n=len(values),metric=name,mean=d.mean(),
                                  group_low=lo,group_high=hi,design_low=left,design_high=right,
                                  gain=(d>1e-10).sum(),loss=(d< -1e-10).sum()))
    save(OUT/"means.csv",means)
    save(OUT/"contrasts.csv",diffs)
    save(OUT/"breakdown.csv",groups)
    for pattern in scores:
        print(pattern,*(round(r["mean"],4)for r in means if r["policy"]==pattern and r["unit"]=="family"))

if __name__=="__main__":
    tests()
    data=read()
    analyze(data,collect(data,Path(sys.argv[1])))
