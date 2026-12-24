"""Reconstruct positions and exact value equality from within-table ranks alone."""
from argparse import ArgumentParser
from collections import defaultdict
from statistics import mean

from dialogue.cli import valid
from grounding.report import interval
from states.archive import read
from study.summary import write_csv
from .source import forms,target,OUT,VIEWS
from .reader import READERS


def restore(r,tables,k):
    saved={(p["view"],p["q"],p["layout"]):p for p in r["predictions"]}
    assert len(saved)==len(r["predictions"])
    layouts=["display","sorted"]if len(saved)==16 else ["display"]
    result={}
    m=len(tables["source"][0])
    n=len(tables["source"])
    used=set()
    for layout in layouts:
        runs={}
        for v in VIEWS:
            src=v.replace("move","value")if layout=="sorted"else v
            for q in range(2):
                p=saved[src,q,layout]
                used.add((src,q,layout))
                c=p["cells"]
                assert not c or valid(c,n,m,False)
                assert 0<p["seen"]<=n*m and 0<=p["tokens"]<=512 and p["visible"]in (0,1)
                if src!=v:
                    first=sorted(range(n),key=tables[src].__getitem__)
                    second=sorted(range(n),key=tables[v].__getitem__)
                    assert [tables[src][i]for i in first]==[tables[v][i]for i in second]
                    remap=dict(zip(first,second))
                    assert remap[target(k,src,q)[0]]==target(k,v,q)[0]
                    c=sorted([remap[i],j]for i,j in c)
                runs[v,q]=dict(cells=c,visible=p["visible"],full=int(p["seen"]==n*m))
        result[layout]=runs
    assert used==saved.keys()
    observed=result["display"]
    result["reuse"]={(v,q):observed["source",q] for v in VIEWS for q in range(2)}
    return result


def measures(tables,k,p):
    raw={}
    hit={}
    coord={}
    for (v,q),x in p.items():
        c=x["cells"]
        raw[v,q]=sorted(tables[v][i][j]for i,j in c)
        r,j=target(k,v,q)
        hit[v,q]=int(raw[v,q]==[tables[v][r][j]])
        coord[v,q]=int(c==[[r,j]])
        assert hit[v,q]>=coord[v,q]
    base=hit["source",0]*hit["source",1]
    answer=dict(source=base,source_cells=coord["source",0]*coord["source",1],
                complete=int(all(x["full"]for x in p.values())),visible=int(all(x["visible"]for x in p.values())),
                valid=int(all(len(x)==1 for x in raw.values())),empty=sum(not a for a in raw.values()),
                point=mean(hit.values()),cell=mean(coord.values()),joint=min(hit.values()),
                joint_cells=min(coord.values()))
    for label in ("value","move"):
        active=stay=base
        shape=1
        for i in range(2):
            v=label+str(i)
            active*=hit[v,i]
            stay*=hit[v,1-i]
            for q in range(2):
                a,b=raw["source",q],raw[v,q]
                shape*=int(len(a)==len(b)==1 and (a!=b)==(q==i))
        jointly=active*stay
        assert jointly<=shape
        answer.update({label:jointly,label+"_active":active,label+"_stay":stay,
                       label+"_pattern":shape,label+"_only":shape-jointly})
    assert answer["joint"]==answer["move"]*answer["value"]
    for k1,select in [("changed",True),("stable",False)]:
        same=[]
        for i in range(2):
            q=i if select else 1-i
            a,b=(raw[v+str(i),q]for v in ("value","move"))
            same.append(int(a==b))
        answer[k1+"_same"]=mean(same)
    answer.update(cost=answer["move"]-answer["value"],drop=answer["value"]*(1-answer["move"]),
                  reverse=answer["move"]*(1-answer["value"]))
    return answer


def analyze(split,method):
    keys=read(OUT/(split+"-keys.jsonl.gz"))
    predictions=read(OUT/(split+"-"+method+".jsonl.gz"))
    seen=set()
    for k,r in zip(keys,predictions,strict=True):
        assert r["uid"]==k["uid"] not in seen
        seen.add(k["uid"])
        t=forms(k["ranks"],k)
        a,b,c=k["positions"]
        assert len({t["source"][i][k["column"]]for i in (a,b,c)})==3
        opts=restore(r,t,k)
        stats={l:measures(t,k,p)for l,p in opts.items()}
        raw=stats["display"]
        assert stats["reuse"]["value"]==raw["source_cells"] and not stats["reuse"]["joint"]
        for layout,v in stats.items():
            if layout=="sorted":
                assert v["changed_same"]==v["stable_same"]==1 and v["value"]==v["move"]
            clean=int(not any(k[z]for z in ("unknown","article","group","matrix","wording")))
            yield dict(method=method,layout=layout,uid=k["uid"],table=k["table"],cluster=k["cluster"],
                literal=k["literal"],shared=k["shared"],clean=clean,
                fully_seen=int(len(t["source"])<64 and all(x["complete"]for x in stats.values())),
                gain=v["joint"]*(1-raw["joint"]),loss=raw["joint"]*(1-v["joint"]),net=v["joint"]-raw["joint"],
                **v)
    assert len(seen)==dict(dev=630,test=1193)[split]


def aggregate(data):
    for view,condition in [("all",lambda r:True),("both",lambda r:r["source"]),("clean_seen",lambda r:r["clean"]and r["fully_seen"]),
                           *[(k,lambda r,k=k:r[k])for k in ("shared","literal","clean","fully_seen","visible","valid")]]:
        for method,layout in sorted({(r["method"],r["layout"])for r in data}):
            g=sorted((r for r in data if (r["method"],r["layout"])==(method,layout)and condition(r)),key=lambda r:r["table"])
            if not g:
                continue
            row=dict(view=view,method=method,layout=layout,tables=len(g),pages=len({r["cluster"]for r in g}))
            for f in "source source_cells complete visible valid empty point cell value move joint joint_cells cost drop reverse value_active value_stay move_active move_stay value_pattern move_pattern value_only move_only changed_same stable_same gain loss net".split():
                vals=[x[f]for x in g]
                row[f]=round(sum(vals),7)
                row[f+"_avg"]=round(mean(vals),8)
                if f in ("cost","net","joint"):
                    row[f+"_lo"]=row[f+"_hi"]=row[f+"_page"]=row[f+"_page_lo"]=row[f+"_page_hi"]=""
                    if view=="all"and layout!="reuse":
                        page=defaultdict(list)
                        for x in g:
                            page[x["cluster"]].append(x[f])
                        mix=[mean(page[p])for p in sorted(page)]
                        row[f+"_page"]=round(mean(mix),8)
                        row[f+"_lo"],row[f+"_hi"]=interval(vals)
                        row[f+"_page_lo"],row[f+"_page_hi"]=interval(mix)
            yield row


def run(split,methods):
    data=[z for m in methods for z in analyze(split,m)]
    summary=list(aggregate(data))
    write_csv(OUT/(split+"-scores.csv"),data)
    write_csv(OUT/(split+"-rates.csv"),summary)
    for r in summary:
        if r["view"]=="all":
            print(*(r[k]for k in ("method","layout","tables","source","source_cells","value","move","joint","joint_cells","net")))


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("split",choices=("test","dev"))
    a=p.parse_args()
    run(a.split,["lexical",*READERS])
