"""Check how far manually refined SQL-conditioned links recover a sufficient table set."""
from collections import defaultdict
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from statistics import fmean
import sys
from .links import read, save

MODELS = ("bm25","bge","e5","cross")
def group(rows, *fields):
    out = defaultdict(list)
    for r in rows: out[tuple(r[k] for k in fields)].append(r)
    return out

def load(indicators, features, links):
    aligned = {r["id"]:r for r in read(links/"mentions.csv")}
    relaxed = group([r for r in read(indicators/"final.csv") if r["ordered"]=="0"],"db","sql")
    scores = group(read(features),"id")
    assert len(aligned)==len(scores)==324 and len(relaxed)==202
    for r in read(indicators/"catalog.csv"):
        a = aligned[r["id"]]
        assert (a["source_match"],a["parsed"],a["invalid"])==("1","1","0")
        assert (a["db"],a["sql"])==(r["db"],r["sql"])
        s = scores[r["id"],]
        assert all(v["db"]==r["db"] for v in s)
        linked = set(a["linked"].split())
        assert linked=={t for k in ("tbl","col","val") for t in a[k].split()} <= {v["table"] for v in s}
        levels = {}
        for m in MODELS:
            order = sorted(s,key=lambda v:(-round(float(v[m]),12),
                    sha256(f"fixed-232/{v['db']}/{v['table']}".encode()).hexdigest()))
            levels[m]=[x["table"] for x in order]
        k,u = set(r["kept"].split()),set(r["named"].split())
        variants = {}
        for v in relaxed[r["db"],r["sql"]]:
            assert k==set(v["complete"].split()) <= set(v["relaxed"].split()) <= u
            variants[v["uncovered"]]=set(v["relaxed"].split())
        yield dict(**a,k=k,u=u,links=linked,variants=variants,levels=levels)

def targets(rows):
    for r in rows:
        l,k,u = r["links"],r["k"],r["u"]
        for arm,options in (("complete",{"":k}),("named",{"":u}),("relaxed",r["variants"])):
            for directory,y in options.items():
                extra = y-k if arm=="relaxed" else set()
                assert not extra or extra=={directory}
                yield dict(id=r["id"],db=r["db"],sql=r["sql"],arm=arm,directory=directory,
                       target=len(y),linked=len(l),hits=len(l&y),missing=len(y-l),excess=len(l-y),
                       missed=int(bool(y-l)),outside=int(bool(l-y)),both=int(bool(y-l and l-y)),
                       exact=int(l==y),covered=int(y<=l),restored=len(extra),restored_linked=len(extra&l),
                       restored_table=len(extra&set(r["tbl"].split())))

def pairwise(rows):
    for (db,sql),grouping in group(rows,"db","sql").items():
        for p,q in combinations(grouping,2):
            assert p["k"]==q["k"] and p["u"]==q["u"]
            for t in sorted(p["links"]^q["links"]):
                a,b = (p,q) if t in p["links"] else (q,p)
                for size in ("true","three"):
                    n = len(a["k"]) if size=="true" else 3
                    yield dict(db=db,sql=sql,with_link=a["id"],without=b["id"],table=t,
                               required=int(t in a["k"]),named=int(t in a["u"]),size=size,
                               **{m:int(t in a["levels"][m][:n])-int(t in b["levels"][m][:n]) for m in MODELS})

def means(cases, fields, measures):
    cells = group(cases,"db","sql")
    stats = [{**dict(db=db,sql=sql), **{k:fmean(x[k] for x in g) for k in measures}}
             for (db,sql),g in cells.items()]
    src = group(stats,"db")
    yield dict(**fields,n=len(cases),programs=len(cells),sources=len(src),
               **{k:sum(x[k] for x in cases) for k in measures},
               **{"sql_"+k:fmean(x[k] for x in stats) for k in measures},
               **{"db_"+k:fmean(fmean(x[k] for x in g) for g in src.values()) for k in measures})

def evaluate(indicators,features,links,output):
    rows = list(load(indicators,features,links))
    rates,diffs = [],[]
    cols = "target linked hits missing excess missed outside both exact covered restored restored_linked restored_table".split()
    output.mkdir(parents=True,exist_ok=True)
    for subset,items in (("all",rows),("matching",[r for r in rows if r["token_match"]=="1"])):
        measures = list(targets(items))
        pairs = list(pairwise(items))
        if subset=="all":
            save(output/"membership.csv",measures)
            save(output/"pairs.csv",pairs)
        for (arm,),samples in group(measures,"arm").items():
            rates.extend(means(samples,dict(subset=subset,arm=arm),cols))
        for (size,required),samples in group(pairs,"size","required").items():
            diffs.extend(means(samples,dict(subset=subset,size=size,required=required),MODELS))
        print(subset,len(items),len({r["sql"] for r in pairs}),"programs with variable links")
    save(output/"rates.csv",rates)
    save(output/"contrasts.csv",diffs)
    for x in rates:
        print(x["subset"],x["arm"],x["n"],x["programs"],x["sources"],*(x[k] for k in cols))

if __name__=="__main__":
    evaluate(*map(Path,sys.argv[1:]))
