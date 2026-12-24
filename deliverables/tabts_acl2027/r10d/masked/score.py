"""Score the archived reports. Read evaluator-side data alone, with no solver execution."""
from collections import Counter,defaultdict
from itertools import product
from statistics import fmean
import csv,gzip,json
import numpy as np
from classic.t4.dispatch import reply,ANSWER
from classic.grade import grade
from replay import BASE,OUT,WORK,SEEDS,ORDERS,SCHEMA,ROOT,check_files,read,inputs

GROUPS=("id","family","sql_group","answer_group","source")
ARMS=["all",*(k+"-"+b for b in ("3","blind","k")for k in ("named","declared","kept")),
      "bm25-k","bge-k","given"]
METRICS="success mean fail missing abstain invalid empty empty_gold cover exact tables rows cells bytes".split()
CONDITIONS=tuple(product(("fill","empty"),("a","b")))

def save(k,rows):
    with (OUT/(k+".csv")).open("w")as h:
        w=csv.DictWriter(h,rows[0].keys(),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

def report():
    check_files()
    info={r["id"]:{k:r[k]for k in GROUPS}for r in csv.DictReader((ROOT/"inventory.csv").read_text().splitlines())}
    keys={r["id"]:r["keys"]for r in read(ROOT/"reference.jsonl")}
    needed={r["id"]:set(r["tables"])for r in read(ROOT/"audit/minimum.jsonl")}
    history={(r["id"],direction,a):int(r["answer_"+a])
             for r in csv.DictReader((BASE/"results/audit46/paired.csv").read_text().splitlines())
             for a in ("a","b")for world,direction in zip(("new","new-reverse"),ORDERS)if r["world"]==world}
    assert len(history)==1600
    points=[]
    issues=[]
    batches=[]
    for src in sorted(SCHEMA):
        records,planned=inputs(src)
        for seed in SEEDS:
            d=json.loads(gzip.decompress((WORK/f"{seed}-{src}.json.gz").read_bytes()))
            answers=d["answers"]
            assert records.keys()==answers.keys()
            for (i,direction),triple in d["problems"]:
                issues.append(dict(id=i,seed=seed,direction=direction,comparisons=triple))
            assert all(grade(dict(keys=keys[i],answer=x),x)for i,x in answers.items())
            for r in d["runs"]:
                tables=r["tables"]
                c=tuple(tables)
                assert r["arms"]==planned[c]and src==r["source"]and seed==r["seed"]
                mode,a,o=r["mode"],r["reader"],r["direction"]
                batches.append(dict(source=src,seed=seed,direction=o,mode=mode,reader=a,batch=r["batch"],
                                    exit=r["code"],expected=len(r["arms"]),actual=len(r["answers"])))
                for i,arms in r["arms"].items():
                    pred=r["answers"].get(i)
                    x,status=reply(i,dict(task=ANSWER),json.dumps(pred))
                    gold=answers[i]
                    missing=int(i not in r["answers"])
                    if missing:status="missing"
                    ok=int(bool(not r["code"]and grade(dict(keys=keys[i],answer=gold),x["answer"])))
                    for j in arms:
                        prior=history[i,o,a]if seed==6841 and j==0 else ""
                        if j==0:assert set(c)==set(SCHEMA[src])
                        if j==12:assert set(c)==needed[i]
                        points.append(dict(**info[i],seed=seed,direction=o,mode=mode,reader=a,arm=ARMS[j],
                          batch=r["batch"],pass_once=ok,old=prior,checked=int(prior==ok)if prior!=""else "",
                          fail=int(r["code"]!=0),missing=missing,invalid=int(status=="invalid"),abstain=int(status=="abstain"),
                          empty=int(x["answer"]==[]),empty_gold=int(gold==[]),cover=int(needed[i]<=set(c)),
                          exact=int(needed[i]==set(c)),tables=len(c),**{k:r[k]for k in ("rows","cells","bytes")}))
    assert len(points)==len(info)*len(SEEDS)*2*4*len(ARMS)
    assert len(points)==len({tuple(x[k]for k in ("id","seed","direction","reader","mode","arm"))for x in points})
    print("old full comparisons",Counter(x["checked"]for x in points if x["old"]!=""))
    print("batch exits",Counter(x["exit"]for x in batches),"gold flags",len(issues))
    (OUT/"issues.json").write_text(json.dumps(issues,indent=2)+"\n")
    save("batches",batches)
    save("answers",points)
    return points

def group(rows,k):
    d=defaultdict(list)
    for r in rows:d[r[k]].append(r)
    return d

def collapse(p):
    out=[]
    for i,records in group(p,"id").items():
        w=records[0]
        base={k:w[k]for k in (*GROUPS,"mode","reader","arm")}
        out.append(dict(**base,success=min(r["pass_once"]for r in records),
            mean=fmean(r["pass_once"]for r in records),
            **{k:fmean(r[k]for r in records)for k in METRICS[2:]}))
    assert len(out)==400
    return out

def rates(p,unit):
    d=group(p,unit)
    return dict(unit=unit,n=len(p),groups=len(d),
                **{k:fmean(fmean(r[k]for r in g)for g in d.values())for k in METRICS})

def compare(chosen,other,unit):
    assert chosen.keys()==other.keys()
    x,y=map(lambda v:group(list(v.values()),unit),(chosen,other))
    assert x.keys()==y.keys()
    mean=lambda g:fmean(r["success"]for r in g)
    per=np.array([mean(x[u])-mean(y[u])for u in sorted(x)])
    rng=np.random.default_rng(8039)
    samples=rng.choice(per,(10000,len(per))).mean(axis=1)
    lo,hi=np.quantile(samples,[.025,.975])
    outcomes=Counter((chosen[i]["success"],other[i]["success"])for i in chosen)
    return dict(unit=unit,groups=len(x),delta=per.mean(),low=lo,high=hi,
                both=outcomes[1,1],won=outcomes[1,0],lost=outcomes[0,1],neither=outcomes[0,0],
                better=sum(per>0),worse=sum(per<0))

def aggregate(points):
    rows,summary,contrasts,per=[],[],[],[]
    for mode,a in CONDITIONS:
        base=dict(mode=mode,reader=a)
        subset=[x for x in points if x["mode"]==mode and x["reader"]==a]
        arms=group(subset,"arm")
        assert set(arms)==set(ARMS)
        primary={}
        for k,p in arms.items():
            tests=[("joint",[r for r in p if r["seed"]!=6841])]
            tests.extend((str(s)+"-"+o,[r for r in p if r["seed"]==s and r["direction"]==o])for s,o in product(SEEDS,ORDERS))
            for label,part in tests:
                q=collapse(part)
                if label=="joint":
                    rows.extend(q)
                    primary[k]={r["id"]:r for r in q}
                    for name,members in group(q,"family").items():
                        per.append(dict(**base,arm=k,family=name,**rates(members,"id")))
                for unit in GROUPS if label=="joint"else ("family","id"):
                    v=dict(**base,arm=k,condition=label,**rates(q,unit))
                    summary.append(v)
                    if label=="joint"and unit=="family"and mode=="fill":
                        print(a,k,*(round(v[t],4)for t in ("success","mean","cover","tables","bytes")))
        for b in ("3","blind","k"):
            for k in ("declared-"+b,"named-"+b,"all","given"):
                for unit in ("family","sql_group","source"):
                    contrasts.append(dict(**base,chosen="kept-"+b,other=k,
                                    **compare(primary["kept-"+b],primary[k],unit)))
    save("per-request",rows)
    save("operations",per)
    save("means",summary)
    save("contrasts",contrasts)

if __name__=="__main__":
    OUT.mkdir(exist_ok=True)
    aggregate(report())
