"""Predict the result on fresh edits using a fixed budget of earlier checks."""
from argparse import ArgumentParser
from statistics import mean

from dialogue.cli import valid
from grounding.report import interval
from states.archive import read
from study.summary import load,write_csv
from .challenge import renew
from .future import EXPECTED,next_edit,views,target
from .joint import models,scores
from .limits import TABLE
from .reader import READERS
from .reorder import layouts
from .source import OUT


def outcome(k,x,length):
    assert k["uid"]==x["uid"]==length["uid"]
    preds=iter(x["predictions"])
    g={"joint":1,"value":1,"order":1}
    for view,t in views(k,k["ranks"]):
        for q in (0,1):
            p=next(preds)
            assert (view,q)==(p["view"],p["q"])
            c=p["cells"]
            assert not c or valid(c,len(t),len(t[0]),False)
            assert 0<p["tokens"]<=min(512,length["length"+str(q)])
            if length["compact"]:
                assert p["tokens"]==length["length"+str(q)]
            if k["table"]==TABLE:
                assert p["peak"]>=256 and not c
            else:
                assert not p["peak"]
            r,j=target(k,view,q)
            a="order"if view=="order"else "value"if view.startswith("value")else "joint"
            g[a]*=int(len(c)==1 and t[c[0][0]][c[0][1]]==t[r][j])
    assert next(preds,None)is None
    return g


def rows(split,reader):
    def stream(tag):
        return read(OUT/(split+"-"+tag+".jsonl.gz"))
    earlier={z["uid"]:z for z in load(OUT/(split+"-budget.csv"))if z["metric"]=="value"and z["reader"]==reader}
    extra=stream(reader+"-extra")
    future=stream(reader+"-future")
    for k,x,y,l in zip(stream("keys"),stream(reader),stream(reader+"-order"),load(OUT/(split+"-lengths.csv")),strict=True):
        assert x["uid"]==y["uid"]==l["uid"]==k["uid"]
        alt=renew(k,107)
        if not alt:
            continue
        z=next(extra)
        assert z["uid"]==alt["uid"]
        new=next_edit(k)
        if not new:
            continue
        goal=outcome(new,next(future),l)
        t=layouts(k,k["ranks"])
        first=models(k,t,x,y)[0]["display"]
        second={(p["view"],p["q"]):p["cells"]for p in z["predictions"]}
        second.update({("source",q):first["source",q]for q in (0,1)})
        a=scores(t,k,first)
        b=scores(layouts(alt,alt["ranks"]),alt,second)
        ref=earlier[k["uid"]]
        for i,(u,v)in enumerate(((a,b),(b,a))):
            start=u["separate"]
            tests=dict(base=0,combo=start*(1-u["move"]),value=start*(1-v["value"]),
                       order=start*(1-v["order"]),other=start*(1-v["move"]))
            tests["mix"]=(tests["value"]+tests["order"])/2
            assert [start,tests["combo"],tests["value"],tests["order"]]==[ref[f+str(i)]for f in ("passed","hit","val","order")]
            yield dict(reader=reader,uid=k["uid"],table=k["table"],strict=ref["strict"],direction=i,
                       passed=start,**tests,**{"later_"+f:v for f,v in goal.items()})
    assert next(extra,None)is None and next(future,None)is None


def performance(g,kind,name,strict):
    n=len(g)
    err=[1-z["later_"+kind]for z in g]
    live=[z["passed"]-z[name]for z in g]
    lit=sum(live)
    missed=sum(x*y for x,y in zip(err,live))
    found=[z[name]*e for z,e in zip(g,err)]
    lost=[z[name]*(1-e)for z,e in zip(g,err)]
    cost=[(z["combo"]-z["mix"])for z in g]
    record=dict(strict=strict,target=kind,screen=name,tables=n//2,starts=n,gated=sum(z["passed"]for z in g),
                errors=sum(err),kept=lit,missed=missed,risk=round(missed/lit,8)if lit else "",
                found=sum(found),lost=sum(lost),balance=sum(found)-sum(lost))
    if name=="combo":
        for f,delta in (("right",[x*y for x,y in zip(cost,err)]),
                        ("wrong",[x*(1-y)for x,y in zip(cost,err)]),
                        ("net",[x*(2*y-1)for x,y in zip(cost,err)])):
            d=[(a+b)/2 for a,b in zip(delta[::2],delta[1::2],strict=True)]
            lo=hi=""
            if not strict and kind=="joint"and min(d)<max(d):
                lo,hi=interval(d)
            record.update({f+"_diff":round(mean(d),8),f+"_lo":lo,f+"_hi":hi})
    return record


def summary(data):
    for reader in READERS:
        for strict in (0,1):
            g=[z for z in data if z["reader"]==reader and (not strict or z["strict"])]
            assert len(g)==2*len({r["table"]for r in g})
            assert all(a["table"]==b["table"]and a["direction"]==0 and b["direction"]==1 for a,b in zip(g[::2],g[1::2]))
            for kind in ("joint","value","order"):
                for name in ("combo","mix","value","order","other","base"):
                    r=performance(g,kind,name,strict)
                    yield dict(reader=reader,**r)


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("split",choices=tuple(EXPECTED))
    s=p.parse_args().split
    data=[z for r in READERS for z in rows(s,r)]
    assert len(data)==4*EXPECTED[s]
    stats=list(summary(data))
    write_csv(OUT/(s+"-future.csv"),data)
    write_csv(OUT/(s+"-future-rates.csv"),stats)
    for r in stats:
        if r["target"]=="joint"and not r["strict"]:
            print(*(r[f]for f in "reader screen tables starts gated kept missed risk found lost balance".split()))
