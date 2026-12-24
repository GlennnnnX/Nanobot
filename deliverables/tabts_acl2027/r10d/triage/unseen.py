"""Leave out an entire table combination. This is an offline stress test, not a blind split."""
from collections import Counter,defaultdict
from hashlib import sha256
from random import Random
from statistics import fmean
import json
import numpy as np
from .design import ROOT, lexical
from .predict import fit, SCHEMAS
from .partition import save
from .folds import BROAD

OUT=ROOT/"results/unseen"

def support(y,target):
    assert len(y)
    if np.any(np.all(y==target,axis=1)):return "seen"
    return "supported" if np.any(y==target,axis=0).all()else "unsupported"

def flags(b):
    rows=[]
    for i,k in enumerate(b["keys"]):
        op=b["family"][i]
        tag={"family":b["family"]!=op,"category":np.array([BROAD[f]!=BROAD[op]for f in b["family"]])}
        rows.append(dict(id=k,**{s:support(b["kept"][m],b["kept"][i])for s,m in tag.items()}))
    return rows

def eval_fold(b,src,prompts,train,test,sp,kind,draw):
    assert not (train&test).any()
    for key in ("sql_group","answer_group"):
        assert not set(b[key][train])&set(b[key][test])
    hist=Counter(b["sql_group"][train])
    w=np.array([1/hist[k]if ok else 0 for k,ok in zip(b["sql_group"],train)])
    y=b["kept"]
    k=lexical(prompts,train,w)
    kernels={"lex":k}
    if draw<0:kernels.update(bge=b["bge"],e5=b["e5"],mean=(k+b["bge"]+b["e5"])/3)
    predictions={method:fit(train,y,w,gram) for method,gram in kernels.items()}
    predictions["prior"]=np.broadcast_to(np.average(y[train],weights=w[train],axis=0),predictions["lex"].shape)
    allowed={tuple(row) for row in y[train]}
    to_list=lambda v:" ".join(sorted(b["tables"][v.astype(bool)]))
    fingerprint=sha256(" ".join(b["keys"][train]).encode()).hexdigest()
    for name,scores in predictions.items():
        for j,score in zip(np.flatnonzero(~train),scores,strict=True):
            if not test[j]:continue
            guess=score>=.5
            assert np.isfinite(score).all()
            hit=int(np.array_equal(guess,y[j]))
            if draw<0:assert tuple(y[j])not in allowed
            else:assert tuple(y[j])in allowed
            if not sp and draw<0:assert not hit
            yield dict(id=b["keys"][j],source=src,family=b["family"][j],sql=b["sql_group"][j],
                       target=to_list(y[j]),supported=int(sp),train=int(train.sum()),groups=len(hist),
                       inputs=fingerprint,method=name,split=kind,trial=draw,chosen=to_list(guess),
                       novel=int(tuple(guess)not in allowed),exact=hit,covered=int(np.all(guess>=y[j])),
                       cost=int(guess.sum()))

def folds(b,src,prompts):
    y,sql,profile=b["kept"],b["sql_group"],b["answer_group"]
    for target in np.unique(y,axis=0):
        test=(y==target).all(axis=1)
        train=~np.isin(profile,profile[test])
        assert not set(sql[test])&set(sql[train])
        answer=support(y[train],target)
        assert answer!="seen"
        sp=answer=="supported"
        yield from eval_fold(b,src,prompts,train,test,sp,"unseen",-1)
        if not sp:continue
        n=len(set(sql[train]))
        for group in sorted(set(sql[test])):
            want=sql==group
            assert np.all(want<=test)
            pool=~np.isin(profile,profile[want])
            good=sorted(set(sql[pool&test]))
            if not good:continue
            candidates=set(sql[pool])
            assert len(candidates)>=n and group not in candidates
            for trial in range(50):
                rng=Random(f"compare-1157/{src}/{group}/{trial}")
                chosen={rng.choice(good)}
                chosen.update(rng.sample(sorted(candidates-chosen),n-1))
                held=np.isin(sql,sorted(chosen))
                yield from eval_fold(b,src,prompts,held,want,True,"exposed",trial)

def summarize(rows):
    cells=defaultdict(list)
    paired={(r["edition"],r["id"]) for r in rows if r["trial"]>=0}
    assert len(paired)==354
    for r in rows:
        units=[r["split"]]
        if r["trial"]<0 and (r["edition"],r["id"]) in paired:units.append("matched")
        for unit in units:
            for src in ("all",r["source"]):
                cells[r["edition"],r["method"],unit,r["supported"],src].append(r)
    for (ed,m,arm,sp,src),g in cells.items():
        for label in ("target","id","sql"):
            buckets=defaultdict(list)
            for r in g:buckets[r[label]].append(r)
            def rate(key):return fmean(fmean(v[key]for v in u)for u in buckets.values())
            yield dict(edition=ed,method=m,split=arm,supported=sp,source=src,unit=label,
                       n=len(buckets),questions=len({v["id"]for v in g}),tests=len(g),
                       exact=rate("exact"),covered=rate("covered"),novel=rate("novel"),cost=rate("cost"))

def main():
    OUT.mkdir(exist_ok=True)
    rows=[]
    design={}
    for ed,sub in (("4.6","graded"),("5.0","revision50")):
        root=ROOT/"work.nosync/triage"/sub
        prompt={q["id"]:q["prompt"]for q in map(json.loads,(root/"requests.jsonl").read_text().splitlines())}
        for src in SCHEMAS:
            with np.load(root/"results/triage"/(src+".npz"),allow_pickle=False)as f:
                b={k:f[k]for k in ("keys","family","sql_group","answer_group","tables","kept","e5","bge")}
            for v in flags(b):assert design.setdefault(v["id"],v)==v
            for r in folds(b,src,[prompt[k]for k in b["keys"]]):rows.append(dict(edition=ed,**r))
            print(ed,src,len(rows),flush=True)
    assert len(design)==400
    check={}
    for r in rows:
        k=r["id"],r["trial"]
        assert check.setdefault(k,r["inputs"])==r["inputs"]
    means=list(summarize(rows))
    for r in means:
        if r["unit"]!="target" or r["source"]!="all"or r["split"]!="unseen":continue
        assert (r["n"],r["questions"])==((16,178)if r["supported"]else(8,222))
    save(OUT/"support.csv",sorted(design.values(),key=lambda r:r["id"]))
    save(OUT/"predictions.csv",rows)
    save(OUT/"means.csv",means)
    for r in means:
        if r["source"]=="all"and r["supported"]and r["unit"]=="target":
            print(r["edition"],r["method"],r["split"],r["questions"],*(round(r[k],5)for k in ("exact","covered","novel")))

if __name__=="__main__":main()
