"""Cells with a competing clause, without it and with the unmodified wording."""
from collections import defaultdict
from statistics import fmean
import json,sys
from classic.release.access import interpret,plan
from triage.readers import cases,raw,save
from switch.score import resolve
from .build import resolve as current
from .score import grade,records,predicted,key
from .run import sessions
from .single import omit,OUT,sessions as reduced

def controls(data,meta,tasks,labels):
    def rule(p):
        text=current(p["source"],p["prompt"])
        policy=resolve(p["export_policy"])if "export_policy"in p else ""
        return json.dumps(sorted(plan(interpret(p["source"],text),policy)))
    rules={k:rule(p)for k,(x,p,y)in data.items()}
    yield "grammar",dict(both=rules)
    batch={}
    for variant in ("both","single","original"):
        view={}
        for k,(x,p,y)in data.items():
            q=p["prompt"]
            if variant=="single":q=omit(q)
            if variant=="original":q=tasks[x["endpoint"]]["prompt"]
            view[k]=x,dict(p,prompt=q),y
        batch[variant]=predicted(view,meta,tasks,labels,"literal")
    yield "lex",batch

def collected(data,model):
    initial=dict(cases(model+"50"))
    def pick(x):
        tag=x["policy"]
        return initial[("core50",x["endpoint"])if tag=="core"else ("doc50",x["endpoint"],tag)]
    full={key(x):r for j,r in sessions(model)for x in j["positions"]}
    one={key(x):r for j,r in reduced(model)for x in j["positions"]}
    original={k:pick(x)for k,(x,p,y)in data.items()}
    for fmt in ("strict","unfenced"):
        yield model+"-"+fmt,{v:{k:raw(r,fmt)for k,r in d.items()}
                    for v,d in (("both",full),("single",one),("original",original))}

def analyze(data,method,batch):
    by=defaultdict(dict)
    for variant,answers in batch.items():
        items,blocks=grade(data,answers,method)
        for r in blocks:
            chosen=[v for v in items if v["pair"]==r["pair"]]
            if variant!="both":assert r["order_changed"]==0
            out=by[r["pair"]].setdefault(variant,{})
            for cond in (("first","last","both")if variant=="both"else(variant,)):
                part=[v for v in chosen if cond not in ("first","last")or v["order"]==int(cond=="last")]
                if cond in ("single","original"):part=[v for v in part if not v["order"]]
                out[cond]=dict(perfect=min(v["exact"]for v in part),
                    **{k:fmean(v[k]for v in part)for k in ("valid","exact","covered")})
    for r in blocks:
        x={k:r[k]for k in ("method","arm","pair","spec","source","operation")}
        parts={k:v for group in by[x["pair"]].values()for k,v in group.items()}
        for tag,stats in parts.items():
            u=stats["perfect"]
            w=parts.get("single",stats)["perfect"]
            yield dict(x,condition=tag,**stats,single_only=int(w>u),variant_only=int(w<u))

def main(model):
    inputs=records()
    data=inputs[0]
    systems=controls(*inputs)if model=="control"else collected(data,model)
    rows=[v for m,batch in systems for v in analyze(data,m,batch)]
    summary=[]
    for unit in ("pair","spec"):
        groups=defaultdict(lambda:defaultdict(list))
        for v in rows:groups[v["method"],v["arm"],v["condition"]][v[unit]].append(v)
        for (method,arm,variant),d in groups.items():
            avg=lambda k:fmean(fmean(r[k]for r in u)for u in d.values())
            stats={k:avg(k)for k in ("perfect","exact","covered","valid","single_only","variant_only")}
            summary.append(dict(method=method,arm=arm,condition=variant,unit=unit,n=len(d),**stats))
            if unit=="pair"and arm in ("crossed","forum"):
                print(method,arm,variant,len(d),*(round(v,3)for v in stats.values()))
    dest=OUT/model
    dest.mkdir(parents=True,exist_ok=True)
    save(dest/"groups.csv",rows)
    save(dest/"rates.csv",summary)

if __name__=="__main__":main(sys.argv[1])
