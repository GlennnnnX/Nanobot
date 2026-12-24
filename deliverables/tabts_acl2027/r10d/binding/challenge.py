"""Independent retrieval requests with optional donor renewal and text-only grading."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean
import json

from dialogue.cli import valid
from states.archive import read,encode
from task.cli import read as lines
from .cli import jobs
from .reader import load_keys
from .source import OUT,digest
from .reorder import layouts,gold
from .values import evaluate


def renew(k,seed):
    if seed is None:
        return k
    p,j=k["positions"],k["column"]
    used={k["ranks"][i][j]for i in p}
    spare=[r for r,x in enumerate(k["ranks"])if x[j]not in used]
    if not spare:
        return
    row=min(spare,key=lambda i:digest(["budget",seed,k["uid"],i]))
    return dict(k,positions=p[:2]+[row],uid=digest(["renew",seed,k["uid"],row]))


def entries(split,home,seed):
    if home:
        source=load_keys(home,split)
    else:
        source=((k,None)for k in read(OUT/(split+"-keys.jsonl.gz")))
    for k,t in source:
        key=renew(k,seed)
        if key:
            yield key,t


def export(split,home,seed,dest):
    tables={}
    requests={}
    for k,t in entries(split,home,seed):
        refs={}
        for v,data in layouts(k,t["rows"]).items():
            h=digest([t["header"],data])[:24]
            obj=dict(table=h,header=t["header"],rows=data)
            assert tables.setdefault(h,obj)==obj
            refs[v]=h
        for i,v,q in jobs(k):
            assert i not in requests
            requests[i]=dict(id=i,table=refs[v],question=t["questions"][q])
    dest.mkdir(parents=True,exist_ok=False)
    for name,data in [("tables",tables),("requests",requests)]:
        with (dest/(name+".jsonl")).open("x")as f:
            f.writelines(encode(data[u])for u in sorted(data))
    print(len(requests),"requests",len(tables),"displays")


def oracle(split,home,seed,text,file):
    with file.open("x")as f:
        for k,t in entries(split,home,seed):
            if text:
                raw=layouts(k,t["rows"])
            for i,v,q in jobs(k):
                r,c=gold(k,v,q)
                ans=dict(id=i,answer=raw[v][r][c])if text else dict(id=i,cells=[[r,c]])
                f.write(encode(ans))


def grade(split,home,seed,text,file):
    submitted={}
    field="answer"if text else "cells"
    for x in lines(file):
        if type(x)!=dict or set(x)!={"id",field}or type(x["id"])!=str or x["id"]in submitted:
            raise ValueError("Malformed or duplicate record")
        submitted[x["id"]]=x[field]
    count=len(submitted)
    scores=[]
    for k,t in entries(split,home,seed):
        data=layouts(k,k["ranks"])
        n,m=len(data["source"]),len(data["source"][0])
        rank={s:p for row,g in zip(t["rows"],k["ranks"],strict=True)for s,p in zip(row,g,strict=True)}if text else {}
        reply={}
        for i,v,q in jobs(k):
            raw=submitted.pop(i,None)
            if text:
                reply[v,q]=rank.get(raw.strip(),-1)if type(raw)==str else -1
            elif valid(raw,n,m,False)and len(raw)==1:
                r,j=raw[0]
                reply[v,q]=data[v][r][j]
            else:
                reply[v,q]=-1
        scores.append(evaluate(data,k,reply,range(max(map(max,data["source"]))+1)))
    if submitted:
        raise ValueError("Unknown request ID")
    avg={s:round(mean(x[s]for x in scores),8)for s in
         "point source value order move separate all extra only_value only_order".split()}
    return dict(split=split,seed=seed,tables=len(scores),expected=14*len(scores),received=count,**avg)


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--inputs",type=Path)
    p.add_argument("--seed",type=int)
    p.add_argument("--split",choices=("dev","test","train"),default="test")
    p.add_argument("--text",action="store_true",help="Submit the exact answer string in the answer field")
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument("--export",type=Path)
    g.add_argument("--oracle",type=Path)
    g.add_argument("--grade",type=Path)
    a=p.parse_args()
    if (a.export or a.text)and not a.inputs:
        p.error("Raw data are needed to export or use text replies")
    if a.export:
        export(a.split,a.inputs,a.seed,a.export)
    elif a.oracle:
        oracle(a.split,a.inputs,a.seed,a.text,a.oracle)
    else:
        print(json.dumps(grade(a.split,a.inputs,a.seed,a.text,a.grade)))
