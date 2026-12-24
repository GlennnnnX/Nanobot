"""Score raw, unedited JSON replies. Neither selection nor scoring executes submitted code."""
from argparse import ArgumentParser
from collections import defaultdict
from datetime import date
from functools import cache
from itertools import product
from pathlib import Path
from statistics import fmean
from zipfile import ZipFile
import csv,io,json,re
from . import cards,edition
from .reading import resolve

BASE=cards.BASE
OUT=BASE/"results/switch"
ACROSS=("id","family","sql_group","answer_group","source")
METRICS=("direct","reverse","opposed","cube","all","exact","valid","abstain","invalid","cover",
         "extra","omit","cost","same_order","same_order_hit","active","active_hit","inactive",
         "inactive_hit","route","route_hit","opposed_exact","dated_exact","direct_exact","all_covered")
DIRECT=("direct0","direct1")
REVERSE=("reverse0","reverse1")
DATED=tuple("dated"+"".join(x)for x in product("01",repeat=3))
OPPOSED=tuple(k for k in DATED if k[5]!=k[6])
TAGS=DIRECT+REVERSE+DATED

def unique(items):
    d=dict(items)
    if len(d)!=len(items):raise ValueError("duplicate keys")
    return d

def decode(raw,allowed):
    try:
        val=json.loads(raw)
        if val is None:return None,"abstain"
        if type(val)is list and all(type(x)is str and x in allowed for x in val)and len(set(val))==len(val):
            return frozenset(val),"submitted"
    except (ValueError,RecursionError):pass
    return None,"invalid"

@cache
def cases(version):
    with ZipFile(BASE/"output/Classic400-v4.6-controller-local.zip")as z:
        meta={r["id"]:r for r in csv.DictReader(io.StringIO(z.read("inventory.csv").decode()))}
    want={(r["id"],r["directory"]):frozenset(r["tables"])for r in
          map(json.loads,(OUT/"certificates.jsonl").read_text().splitlines())}
    assert len(want)==266
    data={}
    for ticket,(i,k),p in edition.routes(version):
        u=resolve(p["export_policy"])
        row=meta[i]
        _,a,b=cards.LOOKUPS[p["source"]]
        assert u in (a,b) and row["source"]==p["source"]
        m=data.setdefault(i,dict({x:row[x]for x in ACROSS},changes=int(want[i,a]!=want[i,b]),
                                    input={},gold={},schema=set(p["schema"])))
        m["input"][k]=ticket
        m["gold"][k]=want[i,u]
        if k.startswith("dated"):
            day,limit=map(date.fromisoformat,re.findall(r"\d{4}-\d{2}-\d{2}",p["export_policy"]))
            kind="before"if day<limit else "boundary"if day==limit else "after"
            assert m.setdefault("date",kind)==kind
            ix=int(k[7])^int(day>=limit)
            assert (a,b)[int(k[5+ix])]==u
        else:assert (a,b)[int(k[-1])]==u
    assert len(data)==133 and sum(m["changes"]for m in data.values())==106
    assert all(tuple(m["input"])==TAGS for m in data.values())
    return data

def records(path):
    raw={}
    with path.open() as f:
        for line in f:
            x=json.loads(line,object_pairs_hook=unique)
            if (type(x)is not dict or set(x)!={"ticket","raw"}or
                type(x["ticket"])is not str or type(x["raw"])is not str or x["ticket"]in raw):
                raise ValueError("bad log record")
            raw[x["ticket"]]=x["raw"]
    return raw

def comparisons(kind):
    yield from (("same_order",l,r)for l,r in zip(DIRECT,REVERSE))
    for k in DATED:
        for j in range(5,8):
            if k[j]=="1":continue
            v=k[:j]+"1"+k[j+1:]
            active=int(k[7])^int(kind!="before")
            if j==7:
                if k in OPPOSED:yield "route",k,v
            else:yield ("active"if j==active+5 else "inactive"),k,v

def effects(m,p):
    gold=m["gold"]
    hits={k:int(p[k]==v)for k,v in gold.items()}
    covers={k:int(p[k]is not None and p[k]>=v)for k,v in gold.items()}
    val=[p[k]is not None for k in TAGS]
    row={k:m[k]for k in (*ACROSS,"date","changes")}
    for name,keys in (("direct",DIRECT),("reverse",REVERSE),("opposed",OPPOSED),("cube",DATED),("all",TAGS)):
        row[name]=int(all(hits[k]for k in keys))
    for name,keys in (("direct",DIRECT),("opposed",OPPOSED),("dated",DATED)):
        row[name+"_exact"]=fmean(hits[k]for k in keys)
    row.update(exact=fmean(hits.values()),cover=fmean(covers.values()),all_covered=int(all(covers.values())),
               valid=fmean(val),extra=fmean(bool((p[k]or set())-gold[k])for k in TAGS),
               omit=fmean(bool(gold[k]-(p[k]or set()))for k in TAGS),
               cost=fmean(len(p[k]or set())for k in TAGS))
    # Operators measure valid equality/change as prescribed. The hit suffix requires both endpoints exact.
    tests=defaultdict(list)
    for label,u,v in comparisons(m["date"]):
        change=gold[u]!=gold[v]
        assert change==bool(m["changes"] and label in ("active","route"))
        tests[label].append(int(p[u]is not None and p[v]is not None and (p[u]!=p[v])==change))
        tests[label+"_hit"].append(hits[u]*hits[v])
    assert [len(tests[k])for k in ("same_order","active","inactive","route")]==[2,4,4,2]
    row.update({k:fmean(v)for k,v in tests.items()})
    return row

def score(data,raw):
    if set(raw)!={t for r in data.values()for t in r["input"].values()}:
        raise ValueError("one raw reply or explicit missing reply required for every ticket")
    result=[]
    for m in data.values():
        d={k:decode(raw[t],m["schema"])for k,t in m["input"].items()}
        row=effects(m,{k:v[0]for k,v in d.items()})
        for status in ("abstain","invalid"):row[status]=fmean(x==status for _,x in d.values())
        assert abs(row["valid"]+row["abstain"]+row["invalid"]-1)<1e-9
        result.append(row)
    return result

def macro(rows,unit):
    groups=defaultdict(list)
    for row in rows:groups[row[unit]].append(row)
    return dict(unit=unit,n=len(rows),groups=len(groups),
                **{k:fmean(fmean(r[k]for r in g)for g in groups.values())for k in METRICS})

def report(rows):
    for name,subset in [("all",rows),("changes",[r for r in rows if r["changes"]]),
                        ("fixed",[r for r in rows if not r["changes"]])]:
        for unit in ACROSS:yield dict(group=name,**macro(subset,unit))
    for attr in ("date","source"):
        for v in sorted({r[attr]for r in rows}):
            part=[r for r in rows if r[attr]==v]
            yield dict(group=v,**macro(part,"id"))

def check():
    assert decode("[]",set())==(frozenset(),"submitted")
    assert decode("null",set())==(None,"abstain")
    for bad in ("", '["x","x"]','["X"]',"NaN","[false]","[[]]","{}",'["x"] trailing'):
        assert decode(bad,{"x"})==(None,"invalid")
    a,b=map(cases,("4.6","4.7"))
    assert a.keys()==b.keys() and all({**a[i],"input":None}=={**b[i],"input":None}for i in a)
    for data in (a,b):
        correct={t:json.dumps(sorted(m["gold"][k]))for m in data.values()for k,t in m["input"].items()}
        rows=score(data,correct)
        assert all(all(r[k]==1 for k in METRICS if k not in ("abstain","invalid","cost","extra","omit"))
                   and not(r["abstain"]or r["invalid"]or r["extra"]or r["omit"])for r in rows)
        for raw,key in (("","invalid"),("null","abstain")):
            rows=score(data,dict.fromkeys(correct,raw))
            assert all(r[key]==1 and r["exact"]==r["inactive"]==r["all"]==0 for r in rows)
        ignore={t:correct[m["input"]["direct0"]]for m in data.values()for t in m["input"].values()}
        rows=score(data,ignore)
        assert sum(r["all"]for r in rows)==27 and sum(r["exact"]for r in rows)==80
        assert sum(r["direct"]for r in rows)==sum(r["opposed"]for r in rows)==27
        try:score(data,dict(correct,bad=""))
        except ValueError:pass
        else:raise AssertionError("extra ticket")
    print("Both editions pass, 133 requests each, 106 changing, 27 invariant.")

if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("version",choices=("4.6","4.7","check"))
    parser.add_argument("file",type=Path,nargs="?")
    args=parser.parse_args()
    if not __debug__:parser.error("assertions required")
    if args.version=="check":check()
    elif args.file is None:parser.error("supply the raw log")
    else:print(json.dumps(list(report(score(cases(args.version),records(args.file)))),indent=2))
