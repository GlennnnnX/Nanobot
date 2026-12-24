"""Re-use the frozen fits with encoder features. Check that all baseline decisions replicate."""
from collections import defaultdict
from hashlib import sha256
from statistics import fmean
from unittest.mock import patch
import csv,json
import numpy as np
from . import score,features
from .build import ROOT
from .matched import analyze
from triage.design import gram
from triage.readers import save

OUT=ROOT/"results/focus/dense"

def encoder(model):
    bank={}
    for group in ("v50","focus"):
        with np.load(ROOT/"work.nosync/triage"/group/(model+".npz"),allow_pickle=False)as f:
            if group=="focus":
                assert list(f["inputs"])==[r["id"]for r in features.cases()]
            else:assert len(f["inputs"])==400
            assert max(f["lengths"])<=512
            for h,vec in zip(f["inputs"],f["embeddings"],strict=True):
                assert h not in bank or np.allclose(bank[h],vec,atol=1e-5)
                bank[h]=vec
    def kernel(prompts,train,weights):
        return gram(np.stack([bank[sha256(x.encode()).hexdigest()]for x in prompts]).astype(float))
    return kernel

def score_all(data,meta,tasks,labels,forms,model):
    with (ROOT/"results/reading50/predictions.csv").open()as f:
        expected={r["id"]:set(r["chosen"].split())for r in csv.DictReader(f)
                  if r["method"]==model and r["train"]=="kept" and r["budget"]=="blind"}
    assert len(expected)==400
    batch={}
    for variant in ("original","single","both","gloss"):
        view={k:(x,dict(p,prompt=forms[k][variant]),y)for k,(x,p,y)in data.items()}
        batch[variant]=score.predicted(view,meta,tasks,labels,"literal")
    changes={}
    for k,(x,p,y) in data.items():
        extra={score.resolve(p["export_policy"])}if "export_policy"in p else set()
        base=set(json.loads(batch["original"][k]))
        assert expected[x["endpoint"]]|extra==base
        if forms[k]["gloss"]==forms[k]["original"]:continue
        new=set(json.loads(batch["gloss"][k]))
        row=dict(model=model,id=x["endpoint"],policy=x["policy"],source=x["source"],operation=x["operation"],
                 before=" ".join(sorted(base)),after=" ".join(sorted(new)),want=" ".join(sorted(y)),
                 was=int(y==base),now=int(y==new),added=int("qualifying"in new-base),
                 removed=int("qualifying"in base-new))
        assert changes.setdefault((row["id"],row["policy"]),row)==row
    return batch,list(changes.values())

def run():
    data,meta,tasks,labels=score.records()
    forms={score.key(x):v for x,v in features.variants()}
    assert len(forms)==len(data)==360
    glossary=[]
    stats=[]
    changes=[]
    for model in ("lex","bge","e5"):
        kernel=score.lexical if model=="lex"else encoder(model)
        with patch.object(score,"lexical",kernel):
            batch,changed=score_all(data,meta,tasks,labels,forms,model)
        glossary+=changed
        rows=list(analyze(data,model,batch))
        stats+=list(score.summarize(score.grade(data,batch["both"],model)[1]))
        counts=defaultdict(list)
        for r in rows:
            for level in ("pair","spec"):
                counts[r["arm"],r["condition"],level].append(r)
        for (arm,v,level),rr in counts.items():
            groups=defaultdict(list)
            for r in rr:groups[r[level]].append(r)
            def macro(k):
                return fmean(fmean(r[k]for r in z)for z in groups.values())
            changes.append(dict(model=model,arm=arm,condition=v,unit=level,n=len(groups),
                perfect=macro("perfect"),exact=macro("exact"),cover=macro("covered")))
        for arm in ("crossed","forum"):
            print(model,arm,[(r["condition"],round(r["n"]*r["perfect"]))for r in changes
                  if r["arm"]==arm and r["model"]==model and r["unit"]=="pair"])
        print(model,"glossary",len(changed),*[sum(r[k]for r in changed)for k in ("was","now","added","removed")])
    OUT.mkdir(exist_ok=True)
    save(OUT/"rates.csv",stats)
    save(OUT/"glossary.csv",glossary)
    save(OUT/"conditions.csv",changes)

if __name__=="__main__":
    assert __debug__
    run()
