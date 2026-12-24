"""Cross-fitted relation selectors from the released similarities. No access to task answers."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import csv
from math import comb

import numpy as np

BASE=Path(__file__).resolve().parents[1]/"results/triage"
LABELS=("named","declared","kept")
FIXED=("bm25","bge","e5","cross")
SCHEMAS=("azure-pdm","bdg2","rel-event","rel-f1","rel-hm","rel-stack")


def read():
    data={}
    for src in SCHEMAS:
        with np.load(BASE/(src+".npz"),allow_pickle=False)as f:
            x={name:f[name]for name in f.files}
        count=Counter(x["sql_group"])
        x["weights"]=np.array([1/count[k]for k in x["sql_group"]])
        data[src]=x
    return data


def fit(train,y,w,k,reg=.1):
    # Weighted kernel regression with an unpenalized intercept. Build training means only.
    weights=w[train]
    p=weights/weights.sum()
    mu=k[:,train]@p
    center=k[:,train]-mu[:,None]-mu[train]+p@mu[train]
    y_train=y[train]
    intercept=p@y_train
    coefficients=np.linalg.solve(center[train]+np.diag(reg/weights),y_train-intercept)
    return intercept+center[~train]@coefficients


def features(x):
    m=x["scores"]
    n=m.shape[1]
    v=(m-m.mean(axis=1,keepdims=True))/np.maximum(1e-9,m.std(axis=1,keepdims=True))
    diff=m[:,:,None,:]-m[:,None,:,:]
    pct=((diff>0).sum(axis=2)+.5*((diff==0).sum(axis=2)-1))/(n-1)
    return np.concatenate([v,pct,np.broadcast_to(x["flags"],(*m.shape[:2],3))],axis=2)


def transferred(train,y,weights):
    a=train.reshape(-1,train.shape[-1])
    b=y.reshape(-1)
    v=np.repeat(weights/train.shape[1],train.shape[1])
    return a,b,v


def leave_domain(data,src,label):
    parts=[]
    for other,b in data.items():
        if other==src:continue
        parts.append(transferred(features(b),b[label],b["weights"]))
    a,y,w=[np.concatenate(z)for z in zip(*parts)]
    mu=np.average(a,axis=0,weights=w)
    off=np.average(y,weights=w)
    center=a-mu
    beta=np.linalg.solve((center.T*w)@center+np.eye(a.shape[1]),center.T@(w*(y-off)))
    return off+(features(data[src])-mu)@beta


def leave_family(b,label):
    y=b[label]
    w=b["weights"]
    predictions={name:np.full(y.shape,np.nan)for name in ("prior","lex","bge","e5","mean")}
    for fam in sorted(set(b["family"])):
        train=b["family"]!=fam
        predictions["prior"][~train]=np.average(y[train],axis=0,weights=w[train])
        kernels=dict(lex=b["lex_"+fam],bge=b["bge"],e5=b["e5"])
        kernels["mean"]=sum(kernels.values())/3
        for name,k in kernels.items():
            predictions[name][~train]=fit(train,y,w,k)
    return predictions


def summarize(chosen,target):
    n=len(chosen)
    diff=target-chosen
    extra=chosen-target
    overlap=len(target&chosen)
    return len(target),len(diff),len(extra),int(not diff),int(not diff and not extra),2*overlap/(len(target)+n)


def predictions(data):
    for src,b in data.items():
        tables=list(b["tables"])
        order={t:sha256(f"fixed-232/{src}/{t}".encode()).hexdigest()for t in tables}
        arms={("fixed","none",s):b["scores"][:,:,j]for j,s in enumerate(FIXED)}
        for label in LABELS:
            for name,array in leave_family(b,label).items():
                arms["family",label,name]=array
            arms["domain",label,"transfer"]=leave_domain(data,src,label)
        for (fold,label,method),scores in arms.items():
            assert np.isfinite(scores).all()
            for j,ident in enumerate(b["keys"]):
                def members(field):
                    return {t for t,x in zip(tables,b[field][j])if x}
                targets={k:members(k)for k in LABELS}
                k=len(targets["kept"])
                ranking=sorted(tables,key=lambda t:(-round(scores[j,tables.index(t)],12),order[t]))
                blind={t for t,x in zip(tables,scores[j])if x>=.5}
                head=set(ranking[:k])
                for budget in (["k"]if fold=="fixed"else ["blind","k"]):
                    chosen=head if budget=="k"else blind
                    row=dict(id=ident,source=src,family=b["family"][j],sql_group=b["sql_group"][j],
                        answer_group=b["answer_group"][j],fold=fold,method=method,train=label,budget=budget,
                        predicted=len(chosen),total=len(tables),chosen=" ".join(sorted(chosen)),rank=" ".join(ranking),
                        random=round(1/comb(len(tables),k),10))
                    for name,gold in targets.items():
                        values=summarize(chosen,gold)
                        for col,v in zip(("count","missing","extra","sufficient","exact","f1"),values,strict=True):
                            row[name+"_"+col]=round(v,10)
                    yield row


def tests():
    # Weighted primal solver independently checks the centered kernel result.
    rng=np.random.default_rng(7)
    x=rng.normal(size=(24,9))
    y=rng.normal(size=(24,6))
    test=np.arange(len(x))%3==0
    w=rng.uniform(low=.1,high=2,size=len(x))
    a=np.column_stack([np.ones(len(x)),x])
    m=a[~test].T*w[~test]
    b=np.linalg.solve(m@a[~test]+np.diag([0]+[.1]*9),m@y[~test])
    z=fit(~test,y,w,x@x.T)
    assert np.allclose(a[test]@b,z)
    y[test]+=10
    assert np.allclose(fit(~test,y,w,x@x.T),z)


if __name__=="__main__":
    tests()
    rows=list(predictions(read()))
    assert len(rows)==400*(4+2*3*6)
    with (BASE/"predictions.csv").open("w")as f:
        w=csv.DictWriter(f,list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(len(rows),"decisions")
