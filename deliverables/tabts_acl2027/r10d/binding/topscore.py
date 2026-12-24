"""Compare the two TAPAS decoders at the same granularity, with all qualifications held fixed."""
from collections import Counter
from statistics import mean
from unittest.mock import patch

from grounding.report import interval
from history import check,score
from states.archive import read
from study.summary import load,write_csv
from . import forecast,orbit,price
from .joint import models,scores
from .one import field,apply,DEST,READERS
from .reorder import layouts,gold
from .source import OUT


def row(info,orig,edit):
    h=dict(**info,**orig,**{"top_"+k:v for k,v in edit.items()})
    for f in ("start","separate","joint","hits"):
        assert orig[f]<=edit[f]
    for z in (orig,edit):
        assert z["start"]>=z["separate"]==z["joint"]+z["extra"]
    h.update(gained_extra=int(edit["extra"]>orig["extra"]),lost_extra=int(edit["extra"]<orig["extra"]))
    return h


def errors(group,t,k,p,rule):
    out=[]
    for i in (0,1):
        v="move"+str(i)
        for q in (0,1):
            a=p[v,q]
            u,j=gold(k,v,q)
            old=gold(k,"source",q)[0]
            pos=value=0
            if len(a)==1:
                w,c=a[0]
                answer=t[v][w][c]
                if answer==t[v][u][j]:
                    continue
                pos=int(q==i and w==old and c==j)
                value=int(q==i and answer==t["source"][old][j])
                assert pos<=value
                cause="column"if c!=j else "stale"if value else "row"
            else:
                cause="multiple"if a else "empty"
            out.append(dict(**group,rule=rule,view=v,q=q,role="affected"if i==q else "stable",
                            kind=cause,initial_cell=pos,previous_value=value))
    assert out
    return out


def wiki(split,r,detail):
    keys=read(OUT/(split+"-keys.jsonl.gz"))
    lengths=load(OUT/(split+"-lengths.csv"))
    file=field(split,r,"original")
    for k,l,x,y in zip(keys,lengths,read(file),apply(file),strict=True):
        assert x["uid"]==y["uid"]==k["uid"]==l["uid"]
        strict=l["compact"]and not any(k[z]for z in ("article","unknown","group","wording","matrix"))
        info=dict(split=split,table=k["table"],uid=k["uid"],reader=r,strict=int(strict),design="swap",m=14)
        t=layouts(k,k["ranks"])
        def runs(z):
            return models(k,t,z,dict(predictions=z["permutations"]))[0]
        a,b=runs(x),runs(y)
        for policy in ("display","sorted"):
            for name,prefix in (("value",""),("cell","cell_")):
                out=[]
                for rule,p in (("standard",a[policy]),("maximum",b[policy])):
                    d=scores(t,k,p)
                    out.append(dict(start=d[prefix+"source"],separate=d[prefix+"separate"],joint=d[prefix+"all"],
                                    extra=d[prefix+"extra"],hits=round(14*d[prefix+"point"])))
                    if policy=="display"and name=="value"and d["extra"]:
                        detail.extend(errors(info,t,k,p,rule))
                yield row(dict(**info,policy=policy,metric=name),*out)


def history(r):
    size=read(score.OUT/"lengths.jsonl.gz")
    markup={z["index"]:z for z in load(score.OUT/"markup.csv")}
    src=field("archive",r,"original")
    hyb=field("archive",r,"hybrid")
    bridge=[{x["uid"]:x for x in ys}for ys in (read(hyb),apply(hyb))]
    for k,n,x,y in zip(score.keys(),size,read(src),apply(src),strict=True):
        z=markup[k["index"]]
        meta=score.profile(k)
        clean=meta["unique"]and z["th0"]and z["th1"]and not meta["templates"]and not any(
              z[j]for j in ("unknown","title_match","id_match","matrix_match"))
        records=[{h["metric"]:h for h in score.readers(k,r,v,n)}for v in (x,y)]
        strict=int(clean and records[0]["value"]["compact"])
        cross=[{h["metric"]:h for h in check.measure(k,r,{k["uid"]:w},b)}for w,b in zip((x,y),bridge)]
        for m in ("value","cell"):
            info=dict(split="archive",table=k["index"],uid=k["uid"],reader=r,strict=strict,metric=m,policy="display")
            for kind in ("reversal","hybrid"):
                def item(d):
                    a=d[m]
                    if kind=="reversal":
                        return dict(start=a["original"],separate=a["separate"],joint=a["joint"],
                                    extra=a["extra"],hits=round(a["individual"]*8))
                    return dict(start=a["A"],separate=a["A"]*a["B"]*a["C"],joint=a["joint"],
                                extra=a["miss_D"],hits=round(a["point"]*8))
                if kind=="hybrid"and meta["one"]:
                    continue
                yield row(dict(**info,design=kind,m=8),*map(item,records if kind=="reversal"else cross))
            def canonical(data,h):
                v=data[m]
                hits=0
                for p in h["predictions"]:
                    if p["layout"]=="sorted"and p["view"]=="00":
                        i,j=score.coordinates(k,"00",p["q"])
                        old=k["arrays"][0]
                        cs=p["cells"]
                        hits+=int(cs==[[i,j]]if m=="cell"else len(cs)==1 and old[cs[0][0]][cs[0][1]]==old[i][j])
                a=int(hits==2)
                return dict(start=a,separate=v["sorted"],joint=v["sorted"],extra=0,hits=round(v["sorted_single"]*8))
            yield row(dict(info,design="reversal",m=8,policy="sorted"),canonical(records[0],x),canonical(records[1],y))


def summary(data):
    fields=("split","reader","metric","policy","design","m")
    for key in sorted({tuple(x[f]for f in fields)for x in data}):
        whole=[x for x in data if tuple(x[f]for f in fields)==key]
        for strict in (0,1):
            g=[x for x in whole if x["strict"]or not strict]
            assert len(g)==len({x["table"]for x in g})
            z=dict(zip(fields,key))
            z.update(strict=strict,tables=len(g))
            for f in "start separate joint extra hits top_start top_separate top_joint top_extra top_hits gained_extra lost_extra".split():
                z[f]=sum(x[f]for x in g)
            for f in ("joint","extra","hits"):
                delta=[x["top_"+f]-x[f]for x in g]
                denom=z["m"]if f=="hits"else 1
                lo=hi=""
                if z["metric"]=="value"and min(delta)!=max(delta):
                    lo,hi=[round(v/denom,8)for v in interval(delta)]
                z[f+"_diff"]=round(mean(delta)/denom,8)
                z[f+"_lo"],z[f+"_hi"]=lo,hi
            yield z


def secondary(s):
    def amended(path):
        if "keys"in path.name:
            return read(path)
        if "-order."in path.name:
            orig=path.with_name(path.name.replace("-order.","."))
            return (dict(uid=x["uid"],predictions=x["permutations"])for x in apply(orig))
        return apply(path)
    with patch.object(price,"read",amended):
        a=[v for r in READERS for v in price.rows(s,r)]
        write_csv(DEST/(s+"-budget-rates.csv"),price.summarize(a))
    def get(path):
        return a if path.name==s+"-budget.csv"else load(path)
    with patch.object(forecast,"read",amended),patch.object(forecast,"load",get):
        b=[v for r in READERS for v in forecast.rows(s,r)]
        write_csv(DEST/(s+"-future-rates.csv"),forecast.summary(b))
    with patch.object(orbit,"read",amended):
        c=[v for r in READERS for v in orbit.records(s,r)]
        write_csv(DEST/(s+"-flip-rates.csv"),orbit.summarize(c))


if __name__=="__main__":
    detail=[]
    data=[v for s in ("test","dev")for r in READERS for v in wiki(s,r,detail)]
    data.extend(v for r in READERS for v in history(r))
    rates=list(summary(data))
    for z in rates:
        if z["metric"]=="value"and not z["strict"]and z["policy"]=="display":
            print(*(z[k]for k in "split design reader tables start separate joint extra top_start top_separate top_joint top_extra".split()))
    print(Counter((z["reader"],z["kind"])for z in detail if z["rule"]=="standard"and z["split"]=="test"))
    write_csv(DEST/"errors.csv",detail)
    write_csv(DEST/"groups.csv",data)
    write_csv(DEST/"rates.csv",rates)
    for s in ("test","dev"):
        secondary(s)
