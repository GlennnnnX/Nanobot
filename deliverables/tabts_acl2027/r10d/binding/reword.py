"""Paired comparison of controlled instructions with the source wording, identical displays."""
from argparse import ArgumentParser
from statistics import mean

from grounding.report import interval
from states.archive import read
from study.summary import load,write_csv
from .exact import entries
from .joint import models,scores
from .reader import READERS
from .reorder import layouts
from .source import OUT,digest
from .values import selected_answers

NAMES=("source","separate","all","extra","cell_source","cell_separate","cell_all","cell_extra","point")


def cases(split,reader):
    parent={(z["uid"],z["method"]):z for z in load(OUT/(split+"-joint.csv"))if z["reader"]==reader}
    old={z["uid"]:z for z in load(OUT/(split+"-lengths.csv"))}
    home=OUT/"named"
    base=read(home/(split+"-"+reader+".jsonl.gz"))
    order=read(home/(split+"-"+reader+"-order.jsonl.gz"))
    length=load(home/(split+"-lengths.csv"))
    # Use source identifiers even when regenerating the symbolic surface check.
    for (k,_),x,y,n in zip(entries(split),base,order,length,strict=True):
        uid=k["parent"]
        assert x["uid"]==y["uid"]==n["uid"]==digest(["literal",True,uid])
        k=dict(k,uid=x["uid"])
        tables=layouts(k,k["ranks"])
        checks={m:z for m,full,z in selected_answers(reader,x,y,tables,k,n)}
        outputs,_=models(k,tables,x,y)
        for m in ("display","sorted"):
            v=scores(tables,k,outputs[m])
            assert v["all"]==checks[m]["all"]and v["extra"]==checks[m]["extra"]
            z=parent[uid,m]
            assert z["table"]==k["table"]
            yield dict(reader=reader,method=m,uid=uid,table=k["table"],clean=z["clean"],literal=k["literal"],
                       compact=int(n["compact"]and old[uid]["compact"]),overlap=k["overlap"],
                       **{h:v[h]for h in NAMES},**{"orig_"+h:float(z[h])if h=="point"else z[h]for h in NAMES},
                       joint_delta=v["all"]-z["all"],extra_delta=v["extra"]-z["extra"])


def summarize(data):
    for reader in READERS:
        for m in ("display","sorted"):
            group=[z for z in data if z["reader"]==reader and z["method"]==m]
            for view,keep in [("all",lambda z:True),("literal",lambda z:z["literal"]),("no_match",lambda z:not z["overlap"]),
                              ("compact",lambda z:z["compact"]),("clean",lambda z:z["clean"]),
                              ("strict",lambda z:z["clean"]and z["compact"]and not z["overlap"])]:
                g=[z for z in group if keep(z)]
                x=dict(reader=reader,method=m,view=view,tables=len(g))
                for f in (*NAMES,*("orig_"+h for h in NAMES),"joint_delta","extra_delta"):
                    vals=[z[f]for z in g]
                    x[f]=round(sum(vals),8)
                    x[f+"_avg"]=round(mean(vals),8)
                    if f.endswith("_delta"):
                        a,b=("","")
                        if view=="all"and min(vals)<max(vals):
                            a,b=interval(vals)
                        x[f+"_lo"],x[f+"_hi"]=a,b
                yield x


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("split",choices=("test","dev"))
    split=p.parse_args().split
    data=[x for m in READERS for x in cases(split,m)]
    rows=list(summarize(data))
    write_csv(OUT/(split+"-named.csv"),data)
    write_csv(OUT/(split+"-named-rates.csv"),rows)
    for x in rows:
        if x["view"]=="all":
            print(*(x[k]for k in "reader method tables source separate all extra orig_all orig_extra".split()))
