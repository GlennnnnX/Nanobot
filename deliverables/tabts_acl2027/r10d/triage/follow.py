"""Cross-fitting, cardinality controls, held-out phrase ablations and a nested calibration."""
from collections import Counter,defaultdict
from hashlib import sha256
import numpy as np
from .predict import fit,LABELS
from .design import lexical
from .folds import inventory,save,DEST

DRAWS=200
SEED=70019
CONTROL=("expected_subset","conditional","majority","uniform_subset","permuted","same_size")

def stratify(groups,rows):
    cells=defaultdict(list)
    for j,g in enumerate(groups):
        cells[g].append(j)
    ids=np.array([idx[0]for idx in cells.values()])
    mapping=np.empty(len(groups),dtype=int)
    for k,idx in enumerate(cells.values()):
        mapping[idx]=k
        for label in rows:
            assert np.all(label[idx]==label[idx[0]])
    return ids,mapping

def controls(b,train,rng):
    d,k=b["declared"][train],b["kept"][train]
    ids,backs=stratify(b["sql_group"][train],[d,k])
    d,k=d[ids],k[ids]
    m=d.sum(axis=1)
    n=k.sum(axis=1)
    assert np.all(k<=d)
    expected=d*(n/m)[:,None]
    scores=rng.random((DRAWS,*d.shape))+2*(1-d)
    uniform=(scores.argsort(axis=-1).argsort(axis=-1)<n[None,:,None]).astype(int)
    assert np.all(uniform.sum(2)==n)and np.all(uniform<=d)
    corpuses={"expected_subset":expected,"uniform_subset":uniform}
    stats=dict(groups=len(ids),shortened=int(sum(m!=n)))
    for kind in ("permuted","same_size"):
        strata=defaultdict(list)
        for j,row in enumerate(d):
            strata[tuple(row)+(int(n[j]) if kind=="same_size" else -1,)].append(j)
        mixture=np.zeros_like(k,dtype=float)
        perm=np.empty((DRAWS,*d.shape),dtype=int)
        stats[kind]=0
        for idx in strata.values():
            mixture[idx]=k[idx].mean(axis=0)
            perm[:,idx]=k[idx][rng.random((DRAWS,len(idx))).argsort(axis=1)]
            if np.any(k[idx]!=k[idx[0]]):
                stats[kind]+=len(idx)
        assert np.all(perm<=d) and np.all(perm.sum(1)==k.sum(0))
        if kind=="same_size":
            assert np.all(perm.sum(2)==n)
        else:
            corpuses["conditional"]=mixture
            corpuses["majority"]=(mixture>=.5).astype(int)
        corpuses[kind]=perm
    return {key:x[...,backs,:]for key,x in corpuses.items()},stats

def calibrate(b,train,prompts):
    idx=np.where(train)[0]
    text=[prompts[j]for j in idx]
    family=b["family"][idx]
    weights=b["weights"][idx]
    matrices={name:np.zeros_like(b[name][train],dtype=float)for name in LABELS}
    for f in sorted(set(family)):
        inner=family!=f
        k=lexical(text,inner,weights)
        for name in LABELS:
            matrices[name][~inner]=fit(inner,b[name][idx],weights,k)
    truth=b["kept"][idx]
    thresholds={}
    for name,scores in matrices.items():
        good=0
        for t in np.arange(1,21)/20:
            passed=np.all((scores>=t)|(truth==0),axis=1)
            if np.average(passed,weights=weights)>=.95:
                good=float(t)
        thresholds[name]=good
    return thresholds

def neighbors(b,train,k,labels,count):
    g=b["sql_group"]
    unique={}
    for j in np.flatnonzero(train):
        unique.setdefault(g[j],[]).append(j)
    rank=np.stack([k[~train][:,ix].max(axis=1)for ix in unique.values()],axis=1)
    y=np.array([labels[ix[0]]for ix in unique.values()])
    order=(-rank).argsort(axis=1,kind="stable")
    return y[order[:,:count]].mean(axis=1)

def variants(prompts):
    short=[q.split(" For display only,")[0] for q in prompts]
    return dict(full=prompts,display_removed=short,stem=[q.split(" Clarifications:")[0]for q in short])

def cross(src,b,groups,prompts,rng):
    y=b["kept"]
    report=[]
    predictions={}
    def fill(key,train,values):
        target=(*values.shape[:-2],*y.shape)
        if key not in predictions:
            predictions[key]=np.full(target,np.nan)
        predictions[key][...,~train,:]=values
    calibration={key:np.zeros(len(y))for key in LABELS}
    for fold,grouping in (("family",b["family"]),("category",groups)):
        for f in sorted(set(grouping)):
            train=grouping!=f
            assert not set(b["sql_group"][train])&set(b["sql_group"][~train])
            for mode,text in variants(prompts).items():
                k=lexical(text,train,b["weights"])
                for label in LABELS:
                    fit_scores=fit(train,b[label],b["weights"],k)
                    fill((fold,mode,"lex",label),train,fit_scores)
                    if mode=="full":
                        for n in (1,5):
                            fill((fold,mode,"knn"+str(n),label),train,neighbors(b,train,k,b[label],n))
                        prior=np.average(b[label][train],weights=b["weights"][train],axis=0)
                        fill((fold,mode,"prior",label),train,np.broadcast_to(prior,fit_scores.shape))
                if mode!="full":continue
                reg=fit(train,np.eye(len(y)),b["weights"],k)[:,train]
                assert np.allclose(reg@y[train],fit(train,y,b["weights"],k))
                if fold=="family":
                    draws,stats=controls(b,train,rng)
                    for label,values in draws.items():
                        fill((fold,mode,"lex",label),train,reg@values)
                    ts=calibrate(b,train,prompts)
                    for name,t in ts.items():
                        calibration[name][~train]=t
                    report.append(dict(source=src,held=f,test=int(sum(~train)),**stats,
                                       **{f"cal_{k}":v for k,v in ts.items()}))
    assert all(np.isfinite(z).all()for z in predictions.values())
    return predictions,calibration,report

def score(scores,kind,b,ties,threshold=None):
    truth=b["kept"]
    n=truth.shape[1]
    if kind=="k" or kind.startswith("cap"):
        perm=np.argsort(ties)
        pos=np.argsort(np.argsort(-scores[...,perm].round(12),axis=-1,kind="stable"),axis=-1)
        rank=pos[...,np.argsort(perm)]
        cap=truth.sum(1)[:,None] if kind=="k"else int(kind[-1])
        chosen=(rank<cap)
    elif kind=="calibrated":
        chosen=(scores>=threshold[:,None])|(threshold[:,None]==0)
    elif kind=="all":
        chosen=np.ones_like(scores,dtype=bool)
    else:
        chosen=scores>=float(kind)
    missing=(truth*(~chosen)).sum(axis=-1)
    extra=((1-truth)*chosen).sum(axis=-1)
    return np.stack([(missing+extra)==0,missing==0,chosen.sum(axis=-1),missing,extra,missing/truth.sum(1)],axis=-1)

FIELDS=["exact","covered","cost","missing","extra","omitted_fraction"]

def run():
    stats=[]
    arrays=defaultdict(list)
    fam=[]
    domain=[]
    rng=np.random.default_rng(SEED)
    for src,b,groups,prompts in inventory():
        fam.extend(b["family"])
        domain.extend([src]*len(b["keys"]))
        pred,cal,summary=cross(src,b,groups,prompts,rng)
        stats.extend(summary)
        ties=[sha256(f"fixed-232/{src}/{t}".encode()).hexdigest()for t in b["tables"]]
        for key,scores in pred.items():
            budgets=["0.5","k"]
            if key[:3]==("family","full","lex") and key[3] in LABELS:
                budgets+=["cap"+str(j)for j in range(1,7)]
                budgets+=[str(j/10)for j in range(1,10)if j!=5]+["calibrated","all"]
            for kind in budgets:
                result=score(scores,kind,b,ties,cal.get(key[3]))
                arrays[key+(kind,)].append(result if result.ndim==3 else result[None,:,:])
        print(src,len(pred),flush=True)
    save("calibration",stats)
    summaries=[]
    pieces=[]
    for key,parts in arrays.items():
        raw=np.concatenate(parts,axis=1)
        assert raw.shape[1]==400
        block=dict(zip(("split","view","method","labels","rule"),key))
        for group,values in (("family",fam),("source",domain)):
            chunks=[]
            for g in sorted(set(values)):
                a=raw[:,np.array(values)==g,:].mean(axis=1)
                chunks.append(a)
                pieces.append(dict(**block,unit=group,level=g,**dict(zip(FIELDS,a.mean(0)))))
            score_by_draw=np.mean(chunks,axis=0)
            lo,hi=np.quantile(score_by_draw,[.025,.975],axis=0)
            summaries.append(dict(**block,unit=group,draws=len(raw),**dict(zip(FIELDS,score_by_draw.mean(0))),
                                  exact_p025=lo[0],exact_p975=hi[0]))
    save("means",summaries)
    save("groups",pieces)
    print(len(summaries),"comparisons")

if __name__=="__main__":
    run()
