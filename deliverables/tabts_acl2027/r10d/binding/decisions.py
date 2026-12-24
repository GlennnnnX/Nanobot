"""Audit the hidden-answer codes against the transported cell, retaining all disagreements."""
from argparse import ArgumentParser
from collections import Counter,defaultdict

from study.summary import load,write_csv
from .adversary import select,LABELS
from .reorder import gold,layouts
from .source import OUT


def outcomes():
    codes=load(OUT/"adversary.csv")
    index={(r["id"],r["reviewer"]):r for r in codes}
    assert len(index)==len(codes)==288
    for name,k,j,order in select():
        view="move"+str(j)
        t=layouts(k,k["ranks"])[view]
        for label,q in zip("ab",order,strict=True):
            rows=[index.pop((name+label,w))for w in "AB"]
            role="affected"if j==q else "stable"
            u,v=gold(k,view,q)
            typed=[]
            for z in rows:
                a,b=z["r"],z["c"]
                assert z["uid"]==k["uid"]and z["role"]==role and z["label"]in LABELS
                assert (a==b=="")or (0<=a<len(t)and 0<=b<len(t[0]))
                assert z["clear"]==(z["label"]=="clear")and (not z["clear"]or a!="")
                assert z["cell"]==((a,b)==(u,v))and z["value"]==(a!=""and t[a][b]==t[u][v])
                typed.append((a,b)if a!=""else None)
            yield dict(uid=k["uid"],role=role,
                       **{w+"_"+f:z[f]for w,z in zip("AB",rows)for f in ("clear","cell","value")},
                       both_answer=int(None not in typed),same_cell=int(typed[0]is not None and typed[0]==typed[1]),
                       same_label=int(rows[0]["label"]==rows[1]["label"]),
                       confirmed=int(all(z["cell"]and z["clear"]for z in rows)))
    assert not index


def counts(data):
    for role in ("all","affected","stable"):
        g=[x for x in data if role=="all"or x["role"]==role]
        by=defaultdict(list)
        for x in g:
            by[x["uid"]].append(x["confirmed"])
        assert len(by)==72 and all(len(v)==(2 if role=="all"else 1)for v in by.values())
        yield dict(role=role,questions=len(g),tables=len(by),both=sum(all(v)for v in by.values()),
                   **{f:sum(z[f]for z in g)for f in g[0]if f not in ("role","uid")})


def compare(data):
    cases=Counter(z["uid"]for z in data if z["confirmed"])
    seen={z["uid"]for z in data}
    values=load(OUT/"test-values.csv")
    assert seen<={z["uid"]for z in values}
    for name,keep in (("sample",seen),("both",{u for u in seen if cases[u]==2}),("rest",{u for u in seen if cases[u]!=2})):
        for r,m in sorted({(z["reader"],z["method"])for z in values}):
            a=[z for z in values if z["uid"]in keep and (z["reader"],z["method"])==(r,m)]
            assert len(a)==len({z["uid"]for z in a})==len(keep)
            yield dict(sample=name,reader=r,method=m,tables=len(a),
                       **{f:sum(z[f]for z in a)for f in ("source","value","order","move","separate","all","extra")})


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--audit-only",action="store_true")
    a=p.parse_args()
    x=list(outcomes())
    summary=list(counts(x))
    write_csv(OUT/"adversary-summary.csv",summary)
    for z in summary:
        print(z)
    if not a.audit_only:
        write_csv(OUT/"adversary-scores.csv",list(compare(x)))
