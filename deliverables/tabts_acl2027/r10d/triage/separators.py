"""Use all tested database pairs to infer minimal sufficient sets, allowing ties."""
from collections import defaultdict
from functools import cache
from itertools import combinations,product
from pathlib import Path
import json,sys
import numpy as np
from classic.universe.functions import disjoint,normalize,save
from . import prospect as trial
from .predict import read

OUT=trial.OUT.with_name("separators")

@cache
def allowed(m):
    # Each entry encodes the subsets covering one constraint as a 64-bit vector.
    return np.array([sum(1<<h for h in range(1<<m)if h&d)for d in range(1<<m)],np.uint64)

def candidates(m,chosen,change):
    r,n,h=chosen.shape
    assert n==len(change)and h==m+1
    ok=np.full((r,n),(1<<(1<<m))-1,np.uint64)
    rows=np.arange(n)
    for i,j in combinations(range(h),2):
        a,b=chosen[:,:,i],chosen[:,:,j]
        sep=change[rows,a,b]
        np.bitwise_and(ok,allowed(m)[a^b],out=ok,where=sep)
    assert ok.all()
    return ok

@cache
def compress(m,key):
    valid=[s for s in range(1<<m)if key>>s&1]
    minimal=[s for s in valid if all(not (key>>(s^(1<<j))&1)for j in range(m)if s>>j&1)]
    k=min(map(int.bit_count,minimal))
    return [s for s in minimal if s.bit_count()==k],minimal

def estimate(m,ok,goal,mode):
    unique,idx=np.unique(ok,return_inverse=True)
    choices=[compress(m,int(z))[mode]for z in unique]
    axes=1<<np.arange(m)
    sizes=np.array([len(s)for s in choices])
    features=np.array([((np.array(s)[:,None]&axes)>0).mean(0)for s in choices])
    support=np.array([sum(1<<h for h in s)for s in choices],np.uint64)
    gold=goal@axes
    idx=idx.reshape(ok.shape)
    hit=((support[idx]>>gold.astype(np.uint64))&1).astype(float)
    return features[idx],np.stack([(sizes[idx]>1),hit,hit/sizes[idx],sizes[idx]],axis=2)

def check():
    samples=np.array(list(combinations(range(8),4)))[:,None,:]
    for states in product((0,1),repeat=8):
        bits=np.array(states)
        sep=(bits[:,None]!=bits)[None]
        coded=candidates(3,samples,sep)
        for (sample,),(key,)in zip(samples,coded):
            sufficient=[]
            for mask in range(8):
                seen={(int(v)&mask,bits[v])for v in sample}
                if len(seen)==len({x for x,y in seen}):sufficient.append(mask)
            shortest,small=compress(3,int(key))
            assert shortest==[u for u in sufficient if u.bit_count()==min(map(int.bit_count,sufficient))]
            assert small==[u for u in sufficient if all(v==u or u&v!=v for v in sufficient)]
            common=set.intersection(*[{j for j in range(3)if u>>j&1}for u in small])
            assert common=={j for j in range(3)if any(v^(1<<j)in sample and bits[v]!=bits[v^(1<<j)]for v in sample)}

def pairs(block,b):
    ts=list(b["tables"])
    m=len(ts)
    index=[sum(1<<block["tables"].index(t)for j,t in enumerate(ts)if v>>j&1)for v in range(1<<m)]
    grids=[]
    for i in b["keys"]:
        raw=block["answers"][i]
        labels={}
        y=[labels.setdefault(normalize(raw[v]),len(labels))for v in index]
        rows={v:raw[index[j]]for j,v in enumerate(y)}
        relation=np.array([[disjoint(rows[j],rows[k])for k in range(len(rows))]for j in range(len(rows))])
        grids.append(relation[np.ix_(y,y)])
    return np.array(grids)

def build(data,folder):
    rng=np.random.default_rng(21901)
    options={(r["id"],r["tables"]):int(r["correct"])/int(r["states"])for r in trial.readcsv(trial.ROOT/"results/universe/joint-options.csv")}
    scores=defaultdict(list)
    for src,b in data.items():
        block=json.loads((folder/f"7237-{src}.json").read_text())
        change=pairs(block,b)
        m=len(b["tables"])
        grid=trial.capacity(b,options)
        _,back=np.unique(b["sql_group"],return_inverse=True)
        for pool in ("shared","independent"):
            ids=back if pool=="independent"else np.zeros_like(back)
            for design in ("star","path","uniform"):
                sampled=trial.sample(rng,m,max(ids)+1,design)[:,ids]
                ok=candidates(m,sampled,change)
                for j,rule in enumerate(("minimum","minimal")):
                    soft,diagnostics=estimate(m,ok,b["kept"],j)
                    scores[pool,design,rule].append(np.concatenate([
                        trial.evaluate(src,b,trial.estimate(b,soft),soft,grid)[:,:,:6],diagnostics],axis=2))
        print(src,"done",flush=True)
    return {key:np.concatenate(parts,axis=1)for key,parts in scores.items()}

def analyze(data,scores):
    OUT.mkdir(exist_ok=True,parents=True)
    rng=np.random.default_rng(36701)
    result=[]
    contrasts=[]
    fields=trial.METRICS[:6]+("tie","contains_target","target_mass","choices")
    for unit in ("family","sql_group","answer_group","keys"):
        ids=np.concatenate([b[unit]for b in data.values()])
        names=np.unique(ids)
        weights=(names[:,None]==ids).astype(float)
        weights/=weights.sum(1,keepdims=True)
        groups={k:weights@x for k,x in scores.items()}
        resample=rng.integers(len(names),size=(10000,len(names)))
        for (pool,design,rule),a in groups.items():
            meta=dict(unit="id"if unit=="keys"else unit,n=len(names),pool=pool,design=design,inference=rule)
            avg=a.mean(axis=1)
            for j,name in enumerate(fields):
                d=avg[:,j]
                lo,hi=np.percentile(d,[2.5,97.5])
                result.append(dict(**meta,metric=name,mean=d.mean(),design_low=lo,design_high=hi))
            if design=="uniform":continue
            delta=a-groups[pool,"uniform",rule]
            by_group=delta.mean(0)
            by_draw=delta.mean(1)
            for j,name in enumerate(fields):
                d=by_group[:,j]
                lo,hi=np.percentile(d[resample].mean(1),[2.5,97.5])
                left,right=np.percentile(by_draw[:,j],[2.5,97.5])
                contrasts.append(dict(**meta,metric=name,mean=d.mean(),group_low=lo,group_high=hi,
                    design_low=left,design_high=right,gain=(d>1e-10).sum(),loss=(d< -1e-10).sum()))
    save(OUT/"means.csv",result)
    save(OUT/"contrasts.csv",contrasts)
    for key in scores:
        print(*key,*(round(r["mean"],4)for r in result if r["unit"]=="family"and
                   (r["pool"],r["design"],r["inference"])==key))

if __name__=="__main__":
    check()
    data=read()
    analyze(data,build(data,Path(sys.argv[1])))
