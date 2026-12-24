"""Check a table-name-only intervention for every source, and the two racing controls."""
from collections import defaultdict
from hashlib import sha256
from statistics import fmean
from unittest.mock import patch
from zipfile import ZipFile
import csv,json
import numpy as np
from . import catalog,embedded,score
from .build import ROOT
from triage.design import gram
from triage.readers import save

OUT=ROOT/"results/focus/catalog"

def encoder(model):
    bank={}
    for folder in ("v50","focus","catalog"):
        with np.load(catalog.WORK.parent/folder/(model+".npz"),allow_pickle=False)as f:
            assert max(f["lengths"])<=512
            if folder=="catalog":assert list(f["inputs"])==[r["id"]for r in catalog.cases()]
            for h,a in zip(f["inputs"],f["embeddings"],strict=True):
                assert h not in bank or np.allclose(a,bank[h],atol=1e-5)
                bank[h]=a
    def kernel(prompts,train,weights):
        return gram(np.stack([bank[sha256(t.encode()).hexdigest()]for t in prompts]).astype(float))
    return kernel

def measure(model,data,info,tasks,targets):
    with (ROOT/"results/reading50/predictions.csv").open()as f:
        original={r["id"]:set(r["chosen"].split())for r in csv.DictReader(f)
                if r["method"]==model and r["train"]=="kept"and r["budget"]=="blind"}
    assert len(original)==400
    kernel=score.lexical if model=="lex"else encoder(model)
    with patch.object(score,"lexical",kernel):
        guesses=score.predicted(data,info,tasks,targets,"literal")
    with (embedded.OUT/"glossary.csv").open()as f:
        archive=[r for r in csv.DictReader(f)if r["model"]==model]
    for v in archive:
        i=v["id"]
        directory={"direct0":"drivers","direct1":"constructors"}[v["policy"]]
        for kind,col in (("original","before"),("definition","after")):
            choice=set(json.loads(guesses[i,kind,""]))
            assert choice|{directory}==set(v[col].split())
    for (i,kind,t),(x,p,gold) in data.items():
        a=original[i]
        b=set(json.loads(guesses[i,kind,t]))
        if kind=="original":assert a==b
        yield dict(model=model,id=i,source=x["source"],kind=kind,mentioned=t,needed=int(t in gold),
             before=" ".join(sorted(a)),after=" ".join(sorted(b)),exact=int(b==gold),cover=int(b>=gold),
             was=int(a==gold),covered=int(a>=gold),change=int(a!=b),added=int(t in b-a),removed=int(t in a-b),
             gain=int(a!=gold==b),loss=int(a==gold!=b),grid=int("qualifying"in b-a))

def aggregate(rows):
    metrics="was exact covered cover change added removed gain loss grid".split()
    for source in ["all",*sorted({r["source"]for r in rows})]:
        part=[r for r in rows if source=="all"or r["source"]==source]
        for needed in ("any",0,1):
            g=[r for r in part if needed=="any"or r["needed"]==needed]
            bins=defaultdict(list)
            for r in g:bins[r["id"]].append(r)
            if not g:continue
            avg=lambda k:fmean(fmean(r[k]for r in b)for b in bins.values())
            yield dict(model=rows[0]["model"],source=source,needed=needed,requests=len(bins),placements=len(g),
                  varied=sum(len({r["after"]for r in b})>1 for b in bins.values()),
                  ever=sum(any(r["loss"]for r in b)for b in bins.values()),
                  **{k:sum(r[k]for r in g)for k in metrics},**{k+"_macro":avg(k)for k in metrics})

def run():
    _,info,tasks,targets=score.records()
    with ZipFile(ROOT/"output/Classic400-v5.0-selection-local.zip")as z:
        schema=json.loads(z.read("schema.json"))
    data={}
    for i,v in catalog.placements():
        x=dict(source=v["source"],operation=info[i]["family"])
        data[i,v["kind"],v["table"]]=x,dict(prompt=v["prompt"],schema=schema[x["source"]]),targets[i]
    assert len(data)==400+1732+57
    records=[]
    rates=[]
    race=[]
    cohort={i for i,k,t in data if k=="definition"}
    for m in ("lex","bge","e5"):
        group=list(measure(m,data,info,tasks,targets))
        records+=group
        stats=list(aggregate([r for r in group if r["kind"]=="mention"]))
        assert [s["placements"]for s in stats[:3]]==[1732,722,1010]
        rates+=stats
        print(m,"varied",stats[0]["varied"],"losses",stats[0]["loss"],"ever",stats[0]["ever"])
        for tag in ("original","dates","mention","schema","definition"):
            z=[r for r in group if r["id"]in cohort and r["kind"]==tag and r["mentioned"]in ("","qualifying")]
            assert len(z)==19
            race.append(dict(model=m,kind=tag,n=len(z),
                **{k:sum(r[k]for r in z)for k in ("was","exact","cover","gain","loss","change","grid")}))
            print(m,tag,race[-1]["exact"],race[-1]["cover"],race[-1]["grid"])
    OUT.mkdir(exist_ok=True)
    save(OUT/"rates.csv",rates)
    save(OUT/"race.csv",race)
    save(OUT/"placements.csv",records)

if __name__=="__main__":
    assert __debug__
    run()
