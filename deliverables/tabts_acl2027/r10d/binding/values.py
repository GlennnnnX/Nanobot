"""One rank-based value score for both cell selectors and free text."""
from argparse import ArgumentParser
from collections import defaultdict
from statistics import mean

from grounding.report import interval
from states.archive import read
from study.summary import load,write_csv
from .generate import jobs
from .joint import models,scores
from .limits import TABLE
from .reorder import ALL,gold,layouts
from .source import OUT

METHODS=("wiki","sqa","lexical","tapex","relaxed")


def evaluate(t,k,reply,classes):
    h={}
    for v in ALL:
        for q in (0,1):
            a,b=gold(k,v,q)
            h[v,q]=int(reply[v,q]==classes[t[v][a][b]])
    base=h["source",0]*h["source",1]
    v,r,c=[base*min(h[m+str(j),q]for j in (0,1)for q in (0,1))for m in ("value","order","move")]
    return dict(source=base,value=v,order=r,move=c,separate=v*r,all=v*r*c,
                extra=v*r*(1-c),only_value=(1-v)*r*c,only_order=v*(1-r)*c,
                point=mean(h.values()),rate=1-c if v*r else "",miss=sum(z==-1 for z in reply.values()))


def text_answers(x,t,k,relaxed):
    assert x["uid"]==k["uid"]
    groups=x["groups"]
    n=max(map(max,t["source"]))+1
    assert len(groups)==n and all(0<=j<=i and groups[j]==j for i,j in enumerate(groups))
    answers={}
    seen={}
    for p,tag in zip(x["predictions"],jobs(),strict=True):
        assert (p["view"],p["q"],p["layout"])==tag and tag not in answers
        assert -1<=p["rank"]<n and -1<=p["relaxed"]<n and 0<p["length"]<=64
        if p["rank"]>=0:
            assert groups[p["rank"]]==p["relaxed"]
        assert seen.setdefault(p["input"],p["response"])==p["response"]
        answers[tag]=p
    full=int(not x["clipped"] and max(p["tokens"]for p in answers.values())<=1024)
    for mode in ("display","sorted"):
        replies={}
        for v in ALL:
            for q in (0,1):
                src=v if mode=="display"else "source"if v.startswith("order")else v.replace("move","value")
                item=answers[src,q,mode]
                replies[v,q]=item["relaxed"if relaxed else "rank"]
        yield mode,full,evaluate(t,k,replies,groups if relaxed else range(n))


def selected_answers(reader,x,y,t,k,lengths):
    assert x["uid"]==y["uid"]==k["uid"]==lengths["uid"]
    choices,_=models(k,t,x,y)
    if reader!="lexical":
        assert x["permutations"]==y["predictions"]
        for p in x["predictions"]+y["predictions"]:
            cap=lengths["length"+str(p["q"])]
            assert 0<p["tokens"]<=min(cap,512)
            if lengths["compact"]:
                assert p["tokens"]==cap
            if k["table"]==TABLE:
                assert p["cells"]==[]
    full=1 if reader=="lexical"else lengths["compact"]
    for mode in ("display","sorted"):
        if mode not in choices:
            continue
        a=choices[mode]
        byrank={(v,q):(t[v][p[0][0]][p[0][1]]if len(p)==1 else -1)for (v,q),p in a.items()}
        result=evaluate(t,k,byrank,range(1+max(map(max,t["source"]))))
        original=scores(t,k,a)
        assert all(original[z]==v for z,v in result.items()if z!="miss")
        yield mode,full,result


def records(split,reader):
    keys=read(OUT/(split+"-keys.jsonl.gz"))
    if reader in ("tapex","relaxed"):
        data=((x,None,None)for x in read(OUT/(split+"-tapex.jsonl.gz")))
    else:
        data=zip(read(OUT/(split+"-"+reader+".jsonl.gz")),read(OUT/(split+"-"+reader+"-order.jsonl.gz")),
                 load(OUT/(split+"-lengths.csv")),strict=True)
    for k,(x,y,e)in zip(keys,data,strict=True):
        t=layouts(k,k["ranks"])
        methods=text_answers(x,t,k,reader=="relaxed")if y is None else selected_answers(reader,x,y,t,k,e)
        clean=int(not any(k[z]for z in ("article","matrix","unknown","wording","group")))
        for mode,full,z in methods:
            if mode=="display":
                original=z
            else:
                assert mode=="sorted"and z["source"]==z["order"]and z["all"]==z["move"]==z["value"]
            yield dict(reader=reader,method=mode,uid=k["uid"],table=k["table"],cluster=k["cluster"],
                    clean=clean,compact=full,literal=k["literal"],shared=k["shared"],**z,
                    gain=int(z["all"]>original["all"]),loss=int(z["all"]<original["all"]),
                    net=z["all"]-original["all"],initial_net=z["source"]-original["source"])


def summarize(data):
    fields="source value order move separate all extra only_value only_order point miss rate gain loss net initial_net"
    for reader,m in sorted({(z["reader"],z["method"])for z in data}):
        part=[z for z in data if z["reader"]==reader and z["method"]==m]
        for view in ("all","compact","clean","strict","literal","shared"):
            def ok(z):
                return view=="all"or (z["compact"]and z["clean"]if view=="strict"else z[view])
            selected=sorted((z for z in part if ok(z)),key=lambda r:r["table"])
            row=dict(reader=reader,method=m,view=view,tables=len(selected),pages=len({z["cluster"]for z in selected}))
            for f in fields.split():
                a=[z[f]for z in selected if z[f]!=""]
                by=defaultdict(list)
                for z in selected:
                    if z[f]!="":
                        by[z["cluster"]].append(z[f])
                row[f]=round(sum(a),8)
                row[f+"_avg"]=round(mean(a),8)if a else ""
                row[f+"_page"]=round(mean(mean(v)for v in by.values()),8)if by else ""
                if f in ("extra","net","rate","initial_net"):
                    lo,hi=("","")
                    if a and view=="all"and min(a)<max(a):
                        lo,hi=interval(a)
                    row[f+"_lo"],row[f+"_hi"]=lo,hi
            yield row


def run(split):
    data=[x for s in METHODS for x in records(split,s)]
    result=list(summarize(data))
    write_csv(OUT/(split+"-values.csv"),data)
    write_csv(OUT/(split+"-value-rates.csv"),result)
    for x in result:
        if x["view"]=="all":
            print(*(x[k]for k in "reader method tables source value order move separate all extra only_value only_order net".split()))


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("split",choices=("test","dev"))
    run(p.parse_args().split)
