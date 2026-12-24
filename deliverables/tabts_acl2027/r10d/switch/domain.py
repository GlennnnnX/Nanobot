"""Controller-side data for the two-directory study. Do not expose labels to the solver."""
from pathlib import Path
from random import Random
from math import ceil
import csv,json
from classic.simulate import SCHEMA,make
from classic.t3.contract import check
from classic.t4.score import ROOT,read
from classic.t4.questions import parse
from classic.t4.rational import Reader
from classic.t4.support import complete,needed
from run import populations

BASE=Path(__file__).resolve().parents[1]
WORK=BASE/"work.nosync/switch"
OUT=BASE/"results/switch"
ROLES={"rel-f1":("drivers","constructors"),"rel-hm":("customers","articles")}
FACT={"rel-f1":"results","rel-hm":"transactions"}
SEEDS=(11,6841,7817,7819)

def required(s):
    if s.src=="rel-hm" and s.field=="sales channel":
        return ("customers",)
    return ROLES[s.src]

def queries(src):
    meta={r["id"]:r for r in csv.DictReader((ROOT/"inventory.csv").read_text().splitlines())}
    refs={r["id"]:r for r in read(ROOT/"reference.jsonl")}
    short={r["id"]:r for r in read(ROOT/"audit/reductions.jsonl")}
    for q in read(ROOT/"requests.jsonl"):
        if q["source"]!=src:continue
        i=q["id"]
        s=parse(q)
        assert set(short[i]["named"])&set(ROLES[src])==set(required(s))
        assert set(short[i]["kept"])==needed(q)
        yield i,(s,q,refs[i],short[i],meta[i])

def original(src,seed):
    db=make(src,11)if seed==11 else {t:r[0]for t,r in populations(src,seed).items()}
    check(src,db)
    return db

def omit(rows,src,seed,u):
    keys=sorted(x[0]for x in rows)
    assert len(keys)==len(set(keys))>1
    Random(f"directory-{src}-{seed}-{u}").shuffle(keys)
    for level,n in (("full",0),("one",1),("5pct",ceil(.05*len(keys))),("20pct",ceil(.2*len(keys))),
                    ("50pct",ceil(.5*len(keys))),("all",len(keys))):
        lost=set(keys[:n])
        yield level,[r for r in rows if r[0]not in lost]

def match(src,data,directories):
    """Filter facts before reading attributes. Every required directory must match."""
    keep={1+ROLES[src].index(t):{r[0] for r in data[t]} for t in directories}
    result=dict(data)
    for f in (FACT[src],"qualifying"):
        if f in data:
            result[f]=[r for r in data[f]if all(r[j]in ids for j,ids in keep.items())]
    return result

def compute(s,q,db,u,cache,projection=False):
    # The unrestricted interpreter sees both physical directories even under key loss.
    # The restricted reader sees exactly K, then computes its own eligible population.
    if projection:
        tables=needed(q)|({u}&set(required(s)))
        db={t:db[t]for t in tables}
        needs=(u,)if u in required(s)else ()
    else:needs=required(s)
    key=projection,tuple(sorted(db)),needs
    if key not in cache:
        b=match(s.src,db,needs)
        if projection:b=complete(s.src,b)
        cache[key]=Reader(b)
    return cache[key].solve(s)

def guarded(s,short,u):
    """Inline a membership semi-join into the reduced query. No extra tables are available."""
    sql=short["sql"]
    if u in short["kept"]or u not in required(s):return sql
    unit=FACT[s.src]if FACT[s.src] in short["kept"]else "qualifying"
    key=SCHEMA[s.src][u].split()[0]
    token="FROM "+unit
    assert sql.count(token)==1 and unit in short["kept"]
    return sql.replace(token,f"FROM (SELECT * FROM {unit} WHERE {key} IN (SELECT {key} FROM {u}))")
