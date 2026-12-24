"""Export and score balanced refreshes, including revision hybrids, with no model dependencies."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from dialogue.cli import valid
from history import score as archive
from history.cross import transfer
from history.reader import sources
from history.check import bits
from states.archive import read,encode
from task.cli import read as lines
from .orbit import gain
from .reader import load_keys
from .source import OUT,forms,digest
from .reversal import VERSIONS


def groups(name,home):
    if name=="history":
        feed=sources(home)if home else ((k,None)for k in archive.keys())
        for k,t in feed:
            rows=t["tables"]if t else k["arrays"]
            yield k,t,rows,transfer(rows,k)if not archive.profile(k)["one"]else []
    else:
        feed=load_keys(home,name)if home else ((k,None)for k in read(OUT/(name+"-keys.jsonl.gz")))
        for k,t in feed:
            views=forms(t["rows"]if t else k["ranks"],k)
            yield k,t,[views[s]for s in VERSIONS],[]


def ids(k,states,extra):
    for i,x in enumerate([*states,*extra]):
        for d in range(2 if i<len(states)else 1):
            rows=x[::-1]if d else x
            for q in (0,1):
                key=digest(["panel",227,k["uid"],i,d,q])[:24]
                p=k["positions"][q]
                a=p[i%2]if isinstance(p,list)else p
                yield key,i,d,q,rows,[len(x)-1-a if d else a,k["column"]]


def export(name,home,dest):
    requests={}
    tables={}
    for k,t,states,extra in groups(name,home):
        for key,i,d,q,rows,loc in ids(k,states,extra):
            handle=digest([t["header"],rows])[:24]
            v=dict(table=handle,header=t["header"],rows=rows)
            assert tables.setdefault(handle,v)==v and key not in requests
            requests[key]=dict(id=key,table=handle,question=t["questions"][q])
    dest.mkdir(parents=True,exist_ok=False)
    for file,items in [("requests",requests),("tables",tables)]:
        with (dest/(file+".jsonl")).open("x")as f:
            f.writelines(encode(items[i])for i in sorted(items))
    print(len(requests),"requests",len(tables),"displays")


def oracle(name,home,dest,text):
    with dest.open("x")as f:
        for k,t,states,extra in groups(name,home):
            for key,i,d,q,rows,(a,j)in ids(k,states,extra):
                hit=dict(answer=rows[a][j])if text else dict(cells=[[a,j]])
                f.write(encode(dict(id=key,**hit)))


def metrics(states,extra,ok):
    p=[]
    response=[]
    for i,t in enumerate(states):
        pair=[int(all(ok[i,d,q]for q in (0,1)))for d in (0,1)]
        p.append(pair[::-1]if t>t[::-1]else pair)
        response.append(pair)
    if len(p)==3:
        u=gain(p)
        both=u["raw"]
        shared=u["shared"]
        independent=u["independent"]
    else:
        a,b=map(min,zip(*p))
        both=a*b
        shared=(a+b)/2
        independent=mean(p[0])*mean(p[1])
    natural=min(z[0]for z in response)
    gate=natural*response[0][1]
    result=dict(original=response[0][0],natural=natural,separate=gate,joint=both,
                extra=gate-both,shared=shared,independent=independent,
                single=mean(ok[i,d,q]for i in range(len(states))for d in (0,1)for q in (0,1)))
    if len(states)==2:
        y=[[int(ok[j,0,q])for q in (0,1)]for j in ((0,2,3,1)if extra else (0,1,0,1))]
        z=bits(y)
        result.update(concurrent=int(bool(extra)),four=z["joint"],hidden=z["hidden"],unique_late=z["miss_D"])
    return result


def grade(name,home,file,text):
    field="answer"if text else "cells"
    pred={}
    for x in lines(file):
        if type(x)!=dict or set(x)!={"id",field}or type(x["id"])!=str or x["id"]in pred:
            raise ValueError("Malformed or duplicate entry")
        pred[x["id"]]=x[field]
    n=len(pred)
    total=0
    groupscores=[]
    for k,t,states,extra in groups(name,home if text else None):
        scores={"value":{}}if text else {"value":{},"cell":{}}
        for key,i,d,q,rows,(a,j)in ids(k,states,extra):
            total+=1
            u=pred.pop(key,None)
            if text:
                hit=type(u)is str and u.strip()==rows[a][j]
            else:
                good=valid(u,len(rows),len(rows[0]),False)and len(u)==1
                hit=good and rows[u[0][0]][u[0][1]]==rows[a][j]
                scores["cell"][i,d,q]=int(good and u==[[a,j]])
            scores["value"][i,d,q]=int(hit)
        groupscores.append({m:metrics(states,extra,h)for m,h in scores.items()})
    if pred:
        raise ValueError("Unknown request identifier")
    result=dict(collection=name,units=len(groupscores),received=n,expected=total)
    for f,stats in groupscores[0].items():
        result[f]={k:round(mean(x[f][k]for x in groupscores),8)for k in stats if k!="concurrent"}
        if name=="history":
            part=[x[f]for x in groupscores if x[f]["concurrent"]]
            result[f+"_concurrent"]=dict(units=len(part),**{k:round(mean(x[k]for x in part),8)for k in ("natural","four","hidden","unique_late")})
    return result


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("collection",choices=("history","train","dev","test"))
    p.add_argument("--inputs",type=Path)
    p.add_argument("--text",action="store_true")
    action=p.add_mutually_exclusive_group(required=True)
    action.add_argument("--export",type=Path)
    action.add_argument("--grade",type=Path)
    action.add_argument("--oracle",type=Path)
    a=p.parse_args()
    if (a.export or a.text)and not a.inputs:
        p.error("Rendering or string grading requires source displays via --inputs")
    if a.export:
        export(a.collection,a.inputs,a.export)
    elif a.oracle:
        oracle(a.collection,a.inputs,a.oracle,a.text)
    else:
        print(json.dumps(grade(a.collection,a.inputs,a.grade,a.text)))
