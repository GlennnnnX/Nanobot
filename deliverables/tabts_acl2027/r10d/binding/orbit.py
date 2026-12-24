"""Correctness with identical marginal accuracy under a balanced reversal test."""
from argparse import ArgumentParser
from itertools import product
from math import prod
from statistics import mean

from dialogue.cli import valid
from grounding.report import interval
from states.archive import read
from study.summary import load,write_csv
from .limits import TABLE
from .reader import READERS
from .reversal import VERSIONS,reversed_tables
from .source import OUT,forms


def gain(p):
    # For each state the two bits are in lexicographic orientation order.
    assert len(p)==3 and all(len(row)==2 for row in p)
    raw=min(min(z)for z in p)
    left,right=map(min,zip(*p))
    independent=prod((a+b)/2 for a,b in p)
    shared=(left+right)/2
    assert raw==left*right and shared-raw==(left!=right)/2 and independent>=raw
    return dict(raw=raw,smaller=left,larger=right,shared=shared,independent=independent,
                gain=shared-raw,other_gain=independent-raw)


def theorem():
    for bits in product((0,1),repeat=12):
        # Three relations, both presentations and two questions.
        scores=[[bits[4*j+2*d:4*j+2*d+2]for d in (0,1)]for j in range(3)]
        p=[list(map(min,z))for z in scores]
        g=gain(p)
        trials=list(product((0,1),repeat=3))
        shared=trials[::7]
        for choices,field in [(trials,"independent"),(shared,"shared")]:
            copies=[sum((scores[j][i]*2 for j,i in enumerate(u)),())for u in choices]
            assert sum(map(sum,copies))==sum(bits)*len(choices)
            assert mean(min(x)for x in copies)==g[field]
            assert sum(sum(min(scores[j][i])for j,i in enumerate(u))for u in choices)*2==sum(map(sum,p))*len(choices)
    print("Checked 4,096 assignments at both the question and the state level")


def results(hits,first):
    # axes are state, orientation (given / reverse / sorted), question
    paired=[[min(x)for x in z]for z in hits]
    oriented=[(p[m],p[1-m])for m,p in zip(first,paired,strict=True)]
    raw=gain(oriented)
    gate=paired[0][1]*min(x[0]for x in paired)
    sorted_all=min(p[2]for p in paired)
    source=sum(sum(z[0])+sum(z[1])for z in hits)
    small=sum(sum(z[m])for z,m in zip(hits,first))
    large=sum(sum(z[1-m])for z,m in zip(hits,first))
    assert small+large==source
    return dict(**raw,separate=gate,extra=gate-raw["raw"],sorted=sorted_all,
            change=sorted_all-raw["raw"],vs_shared=sorted_all-raw["shared"],
            vs_independent=sorted_all-raw["independent"],gain_sort=int(sorted_all>raw["raw"]),
            loss_sort=int(sorted_all<raw["raw"]),successes=source,paired=sum(sum(p[:2])for p in paired),
            small=small,large=large,sort=sum(sum(z[2])for z in hits),
            small_pairs=sum(p[0]for p in oriented),large_pairs=sum(p[1]for p in oriented),
            unstable=sum(a!=b for a,b in oriented),no_orientation=int(any(not a and not b for a,b in oriented)))

def flags(k,r,x,y,length):
    assert x["uid"]==k["uid"]==y["uid"]==length["uid"]
    text=r=="tapex"
    if text:
        assert x["groups"]==y["groups"]and x["clipped"]==y["clipped"]
        full=not x["clipped"]and max(p["tokens"]for p in x["predictions"]+y["predictions"])<=1024
    else:
        full=bool(length["compact"])
    t=forms(k["ranks"],k)
    rev=reversed_tables(k,k["ranks"])
    p={(a["view"],a["q"],a.get("layout","display")):a for a in x["predictions"]+y["predictions"]}
    assert len(y["predictions"])==6 and len(p)==6+len(x["predictions"])
    first=[]
    h={key:[]for key in (("value",)if text else ("value","cell"))}
    orient=set()
    for i,v in enumerate(VERSIONS):
        backward="flip"+str(i)
        a,b=t[v],rev[backward]
        assert a==b[::-1]and a!=b
        first.append(int(a>b))
        orient.add(tuple(map(tuple,min(a,b))))
        for g in h.values():
            g.append([])
        for j,(name,order,rows)in enumerate([(v,"display",a),(backward,"display",b),(v,"sorted",a)]):
            for g in h.values():
                g[i].append([])
            for q in (0,1):
                z=p[name,q,order]
                u=k["positions"][q]
                u=len(a)-1-u if j==1 else u
                column=k["column"]
                target=rows[u][column]
                assert rows.count(rows[u])==1
                assert target==k["ranks"][k["positions"][2 if i==q+1 else q]][column]
                if text:
                    assert 0<z["length"]<=64 and -1<=z["rank"]<len(x["groups"])
                    right=z["rank"]==target
                else:
                    c=z["cells"]
                    assert not c or valid(c,len(a),len(a[0]),False)
                    if j==1:
                        assert 0<z["tokens"]<=min(length["length"+str(q)],512)
                        if full:
                            assert z["tokens"]==length["length"+str(q)]
                        assert (z["peak"]>=256)==(k["table"]==TABLE)
                        if z["peak"]:
                            assert not c
                    h["cell"][i][j].append(int(c==[[u,column]]))
                    right=len(c)==1 and rows[c[0][0]][c[0][1]]==target
                h["value"][i][j].append(int(right))
    assert len(orient)==3
    clean=not any(k[z]for z in ("article","unknown","group","wording","matrix"))
    for metric,d in h.items():
        z=results(d,first)
        yield dict(reader=r,metric=metric,uid=k["uid"],table=k["table"],clean=int(clean),compact=int(full),
                   strict=int(full and clean),switch=int(len(set(first))>1),**z)


def records(split,reader):
    def stream(s):
        return read(OUT/(split+"-"+s+".jsonl.gz"))
    inputs=stream("keys"),stream(reader),stream(reader+"-flip"),load(OUT/(split+"-lengths.csv"))
    for k,x,y,l in zip(*inputs,strict=True):
        yield from flags(k,reader,x,y,l)


def summarize(data):
    for r,m in sorted({(a["reader"],a["metric"])for a in data}):
        for view in ("all","compact","strict"):
            g=[z for z in data if (z["reader"],z["metric"])==(r,m)and (view=="all"or z[view])]
            n=len(g)
            assert n==len({z["table"]for z in g})
            assert sum(z["small_pairs"]+z["large_pairs"]-z["paired"]for z in g)==0
            row=dict(reader=r,metric=m,view=view,tables=n)
            for f in list(g[0])[7:]:
                v=[z[f]for z in g]
                row[f]=sum(v)
                if f in ("gain","other_gain","vs_shared","vs_independent","change","extra"):
                    a=b=""
                    if view=="all"and m=="value"and min(v)<max(v):
                        a,b=interval(v)
                    row[f+"_lo"],row[f+"_hi"]=a,b
            yield row


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("split",choices=("dev","test"))
    args=p.parse_args()
    theorem()
    data=[x for r in (*READERS,"tapex")for x in records(args.split,r)]
    out=list(summarize(data))
    write_csv(OUT/(args.split+"-flip.csv"),data)
    write_csv(OUT/(args.split+"-flip-rates.csv"),out)
    for z in out:
        if z["view"]=="all":
            print(*(z[k]for k in "reader metric tables raw separate extra smaller larger shared independent sorted".split()))
