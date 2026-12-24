"""Compare equal numbers of requests, counterbalancing which donor was tested first."""
from argparse import ArgumentParser
from statistics import mean

from dialogue.cli import valid
from grounding.report import interval
from states.archive import read
from study.summary import load,write_csv
from .challenge import renew
from .joint import models,scores
from .limits import TABLE
from .reader import READERS
from .reorder import ALL,layouts
from .source import OUT


def effects(own,other,field):
    passed=own[field+"separate"]
    hit=own[field+"extra"]
    val=passed*(1-other[field+"value"])
    order=passed*(1-other[field+"order"])
    shared=passed*other[field+"separate"]
    return dict(passed=passed,hit=hit,val=val,order=order,mix=(val+order)/2,
                vs_value=hit-val,vs_order=hit-order,vs_mix=hit-(val+order)/2,shared=shared,
                exclusive=shared*hit,repeat=shared*hit*other[field+"extra"])


def rows(split,reader):
    def source(tag):
        return read(OUT/(split+"-"+tag+".jsonl.gz"))
    extra=source(reader+"-extra")
    inputs=zip(source("keys"),source(reader),source(reader+"-order"),load(OUT/(split+"-lengths.csv")),strict=True)
    for k,x,y,length in inputs:
        assert k["uid"]==x["uid"]==y["uid"]==length["uid"]
        other=renew(k,107)
        if not other:
            continue
        record=next(extra)
        assert record["uid"]==other["uid"]
        t=layouts(k,k["ranks"])
        original=models(k,t,x,y)[0]["display"]
        alt={("source",q):original["source",q]for q in (0,1)}
        for p in record["predictions"]:
            v,q=p["view"],p["q"]
            c=p["cells"]
            assert (v,q)not in alt and (not c or valid(c,len(k["ranks"]),len(k["ranks"][0]),False))
            assert 0<p["tokens"]<=min(512,length["length"+str(q)])
            if length["compact"]:
                assert p["tokens"]==length["length"+str(q)]
            if k["table"]==TABLE:
                assert p["peak"]>=256 and not c
            else:
                assert not p["peak"]
            alt[v,q]=c
        assert set(alt)=={(v,q)for v in ALL for q in (0,1)}
        a=scores(t,k,original)
        b=scores(layouts(other,k["ranks"]),other,alt)
        assert a["source"]==b["source"]
        clean=not any(k[z]for z in ("article","unknown","group","wording","matrix"))
        for name,field in (("value",""),("cell","cell_")):
            first,second=effects(a,b,field),effects(b,a,field)
            assert first["shared"]==second["shared"] and first["repeat"]==second["repeat"]
            yield dict(reader=reader,metric=name,uid=k["uid"],table=k["table"],cluster=k["cluster"],
                       strict=int(clean and length["compact"]),both=first["shared"],
                       only_combo=max(first["exclusive"],second["exclusive"]),
                       **{f+str(i):z for i,row in enumerate((first,second))for f,z in row.items()})
    assert next(extra,None)is None


def summarize(data):
    for reader in READERS:
        for metric in ("value","cell"):
            for strict in (0,1):
                g=[r for r in data if r["reader"]==reader and r["metric"]==metric and (not strict or r["strict"])]
                assert len(g)==len({z["table"]for z in g})
                for arms in ("0","1","01"):
                    row=dict(reader=reader,metric=metric,strict=strict,direction="both"if arms=="01"else arms,
                             tables=len(g),pass_both=sum(r["both"]for r in g),only_combo=sum(r["only_combo"]for r in g))
                    for field in "passed hit val order mix vs_value vs_order vs_mix shared exclusive repeat".split():
                        x=[mean(r[field+i]for i in arms)for r in g]
                        row[field]=sum(x)*len(arms)
                        row[field+"_avg"]=round(mean(x),8)
                        row[field+"_rate"]=round(row[field]/row["passed"],8)if row["passed"]else ""
                        if field.startswith("vs_"):
                            lo=hi=""
                            if arms=="01"and metric=="value"and not strict and min(x)<max(x):
                                lo,hi=interval(x)
                            row[field+"_lo"],row[field+"_hi"]=lo,hi
                    yield row


def run(split):
    d=[x for s in READERS for x in rows(split,s)]
    n=dict(test=1157,dev=595)[split]
    assert len(d)==4*n
    r=list(summarize(d))
    write_csv(OUT/(split+"-budget.csv"),d)
    write_csv(OUT/(split+"-budget-rates.csv"),r)
    for x in r:
        if not x["strict"]and x["direction"]=="both":
            print(*(x[k]for k in "reader metric tables passed hit val order vs_mix_avg pass_both only_combo".split()))


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("split",choices=("test","dev"))
    run(p.parse_args().split)
