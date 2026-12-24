"""A record lookup with position fallback can pass separate tests and fail their composition."""
from argparse import ArgumentParser
from collections import defaultdict
from statistics import mean

from dialogue.cli import valid
from grounding.report import interval
from states.archive import read
from study.summary import write_csv
from .reader import READERS
from .source import OUT
from .score import restore
from .reorder import layouts,gold,ALL


def cache(t,seed):
    predictions={}
    for v,rows in t.items():
        for q,cells in enumerate(seed):
            answer=cells
            if len(cells)==1:
                i,j=cells[0]
                old=t["source"][i]
                if old in rows:
                    answer=[[rows.index(old),j]]
            predictions[v,q]=answer
    return predictions


def scores(t,k,p):
    hits,cells={},{}
    for v in ALL:
        for q in (0,1):
            a=p[v,q]
            r,j=gold(k,v,q)
            hits[v,q]=int(len(a)==1 and t[v][a[0][0]][a[0][1]]==t[v][r][j])
            cells[v,q]=int(a==[[r,j]])
    result={}
    for metric,h in (("",hits),("cell_",cells)):
        base=h["source",0]*h["source",1]
        changes={}
        for mode in ("value","order","move"):
            changes[mode]=base*min(h[mode+str(i),q] for i in (0,1)for q in (0,1))
        a,b,c=(changes[v]for v in ("value","order","move"))
        d=dict(source=base,value=a,order=b,move=c,separate=a*b,all=a*b*c,
              extra=a*b*(1-c),only_value=(1-a)*b*c,only_order=a*(1-b)*c,
              point=mean(h.values()),rate=(1-c)if a*b else "")
        result.update({metric+key:x for key,x in d.items()})
    return result


def theorem(split):
    count=0
    for k in read(OUT/(split+"-keys.jsonl.gz")):
        t=layouts(k,k["ranks"])
        ans=cache(t,[[gold(k,"source",q)]for q in (0,1)])
        h=scores(t,k,ans)
        assert h["extra"]==h["cell_extra"]==1
        for i in range(2):
            for q in (0,1):
                c=gold(k,"move"+str(i),q)
                r,j=c
                actual=ans["move"+str(i),q]
                v=t["move"+str(i)]
                assert (actual==[c])==(i!=q)
                assert (v[actual[0][0]][j]==v[r][j])==(i!=q)
        count+=1
    assert count==dict(test=1193,dev=630,train=4361)[split]
    print("Verified the cache counterexample on",count,split,"tables")


def models(k,t,x,y):
    choices=restore(x,t,k)
    extra={(z["view"],z["q"]):z for z in y["predictions"]}
    assert set(extra)=={("order"+str(i),q)for i in range(2)for q in range(2)}and len(extra)==len(y["predictions"])
    n=len(t["source"])
    m=len(t["source"][0])
    full=n<64
    for (v,q),z in extra.items():
        cells=z["cells"]
        assert not cells or valid(cells,n,m,False)
        choices["display"][v,q]=dict(cells=cells,visible=z["visible"],full=int(z["seen"]==n*m))
        choices["reuse"][v,q]=choices["display"]["source",q]
        if "sorted"in choices:
            source=choices["sorted"]["source",q]
            a=sorted(range(n),key=t["source"].__getitem__)
            b=sorted(range(n),key=t[v].__getitem__)
            ref=dict(zip(a,b))
            assert all(t["source"][i]==t[v][j]for i,j in ref.items())
            assert ref[gold(k,"source",q)[0]]==gold(k,v,q)[0]
            choices["sorted"][v,q]=dict(source,cells=sorted([ref[i],j]for i,j in source["cells"]))
    full&=all(p["full"]for opt in choices.values()for p in opt.values())
    result={s:{key:p["cells"]for key,p in opt.items()}for s,opt in choices.items()}
    result["cache"]=cache(t,[result["display"]["source",q]for q in (0,1)])
    return result,int(full)


def records(split,reader):
    keys=read(OUT/(split+"-keys.jsonl.gz"))
    x=read(OUT/(split+"-"+reader+".jsonl.gz"))
    y=read(OUT/(split+"-"+reader+"-order.jsonl.gz"))
    for k,r,z in zip(keys,x,y,strict=True):
        assert k["uid"]==r["uid"]==z["uid"]
        t=layouts(k,k["ranks"])
        opts,full=models(k,t,r,z)
        results={m:scores(t,k,ans)for m,ans in opts.items()}
        clean=int(not any(k[g]for g in ("unknown","article","group","matrix","wording")))
        raw=results["display"]
        assert results["cache"]["extra"]>=raw["cell_source"] and not results["reuse"]["all"]
        for method,d in results.items():
            if method=="sorted":
                assert d["source"]==d["order"]and d["value"]==d["move"]==d["all"]
            yield dict(uid=k["uid"],table=k["table"],cluster=k["cluster"],reader=reader,method=method,
                    full=full,clean=clean,literal=k["literal"],shared=k["shared"],**d,
                    gain=int(d["all"]>raw["all"]),loss=int(d["all"]<raw["all"]),net=d["all"]-raw["all"],
                    initial_net=d["source"]-raw["source"])


def summaries(entries):
    for (reader,method)in sorted({(z["reader"],z["method"])for z in entries}):
        xs=[z for z in entries if z["reader"]==reader and z["method"]==method]
        for view in ("all","clean","full","strict","literal","shared"):
            def allowed(z):
                return view=="all" or (z["full"]and z["clean"]if view=="strict"else z[view])
            data=sorted((z for z in xs if allowed(z)),key=lambda r:r["table"])
            x=dict(reader=reader,method=method,view=view,tables=len(data),pages=len({r["cluster"]for r in data}))
            for f in "source value order move separate all extra only_value only_order rate point cell_source cell_separate cell_all cell_extra cell_rate net gain loss initial_net".split():
                by=defaultdict(list)
                for z in data:
                    if z[f]!="":
                        by[z["cluster"]].append(z[f])
                avg=[mean(by[g])for g in sorted(by)]
                vals=[z[f]for z in data if z[f]!=""]
                x[f]=round(sum(vals),8)
                x[f+"_avg"]=round(mean(vals),8)if vals else ""
                x[f+"_page"]=round(mean(avg),8)if avg else ""
                if f in ("extra","net"):
                    for suffix,v in (("",vals),("_page",avg)):
                        a,b=("","")
                        if view=="all"and method in ("display","sorted") and any(v):
                            a,b=interval(v)
                        x[f+suffix+"_lo"]=a
                        x[f+suffix+"_hi"]=b
            yield x


def run(split,readers):
    data=[v for s in readers for v in records(split,s)]
    rows=list(summaries(data))
    write_csv(OUT/(split+"-joint.csv"),data)
    write_csv(OUT/(split+"-summary.csv"),rows)
    for x in rows:
        if x["view"]=="all":
            print(*(x[g]for g in ("reader","method","tables","source","value","order","move","separate","all","extra","only_value","only_order","cell_all")))


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("split",choices=("test","dev","train"))
    p.add_argument("--check",action="store_true")
    a=p.parse_args()
    if a.check:
        theorem(a.split)
    else:
        run(a.split,["lexical",*READERS])
