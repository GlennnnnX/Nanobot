"""Read-only browser of generated evidence. Keep separate from solver-facing files."""
from collections import Counter
from functools import cache
from pathlib import Path
import csv, gzip, json
from canonical import typed
from cards import eligibility
from classic.t4.minimum import SUPPLEMENT, digest, disjoint, normalize
from classic.t4.worlds import construct
from domain import BASE, OUT, WORK, ROOT, ROLES, SCHEMA, original, omit, read

def difference(src, name, rows1, rows2):
    a,b=map(Counter,(rows1,rows2))
    def delta(x,y):
        d=x-y
        return {"total":x.total(),"distinct":len(x),"unique":d.total(),"sample":list(d.items())[:2]}
    return {"columns":SCHEMA[src][name],"a":delta(a,b),"b":delta(b,a)}

@cache
def panel(file):
    p=json.loads((ROOT/"panels"/file).read_text())
    points=p["points"]
    src=p["source"]
    data=json.loads(gzip.decompress((WORK/"typed"/(file+".gz")).read_bytes()))
    targets={tuple(x.split("="))for v in points for x in v["changes"].split()}
    pool=construct(src,p["seed"],p["family"],{(t,c) for t,c in targets if c!="b1"and c not in SUPPLEMENT})
    tables=data["tables"]
    assert sorted(pool)==tables
    versions={(t,c):typed(src,t,r) for t,group in pool.items() for c,r in group.items()}
    hashes={k:digest(k[0],src,r).hex() for k,r in versions.items()}
    lookup={}
    for row in data["points"]:
        j=row["j"]
        pt=points[j]
        assert pt["id"]==row["id"] and normalize(pt["answer"])==normalize(row["value"])
        codes=dict(x.split("=") for x in pt["changes"].split())
        assert [hashes[t,codes.get(t,"b0")] for t in tables]==row["state"]
        lookup[j]=row,codes
    assert len(lookup)==len(points)
    return src,tables,versions,lookup

@cache
def extra(src,t,seed):
    data=json.loads((WORK/"versions"/f"{seed}-{t}.json").read_text())
    db={k:typed(src,k,r) for k,r in original(src,seed).items()}
    sets=dict(omit(db[t],src,seed,t))
    for u in ("full","one"):
        x=dict(db,**{t:sets[u]})
        assert sorted(x)==data["tables"]
        assert [digest(k,src,x[k]).hex() for k in sorted(x)]==data["worlds"][u]["state"]
    return data,difference(src,t,sets["full"],sets["one"])

def wrap(table,names,loc,a,b,left,right,delta):
    changed=[k for k,x,y in zip(names,a,b,strict=True) if x!=y]
    assert changed==[table] and disjoint(left,right)
    return dict(origin=loc,first=dict(zip(names,a)),second=b[names.index(table)],
                left=left,right=right,diff=delta)

@cache
def compare(file,t,c,d):
    src,_,v,_=panel(file)
    return difference(src,t,v[t,c],v[t,d])

def core(i,t,pair):
    (file,j),(second,k)=pair
    assert second==file
    _,names,_,lookup=panel(file)
    a,x=lookup[j]
    b,y=lookup[k]
    assert i==a["id"]==b["id"]
    delta=compare(file,t,x.get(t,"b0"),y.get(t,"b0"))
    loc=f"{file}  ·  points {j} and {k} (zero-based)"
    return wrap(t,names,loc,a["state"],b["state"],a["value"],b["value"],delta)

def one(i,src,t):
    for seed in (7817,7819,6841,11):
        d,delta=extra(src,t,seed)
        a,b=[d["worlds"][level]for level in ("full","one")]
        x,y=[z["answers"][i]["value"] for z in (a,b)]
        if x and y and disjoint(x,y):
            assert delta["a"]["unique"]==1 and delta["b"]["unique"]==0
            return wrap(t,d["tables"],f"Directory test  ·  seed {seed}  ·  full and one",
                        a["state"],b["state"],x,y,delta)
    raise AssertionError(i)

def index(root,stem):
    rows=read(root/(stem+".jsonl"))
    return {r["id"]:r for r in rows}

def build():
    latest=BASE/"work.nosync/classic50/controller"
    folders={"5.0":latest,"4.6":ROOT}
    req={v:index(p,"requests") for v,p in folders.items()}
    refs=index(ROOT,"reference")
    cuts=index(ROOT,"audit/reductions")
    assert refs==index(latest,"reference") and cuts==index(latest,"audit/reductions")
    labels={(r["id"],r["directory"]):r["proofs"] for r in read(OUT/"canonical.jsonl")}
    items={}
    for row in csv.DictReader((latest/"inventory.csv").open()):
        i,src=row["id"],row["source"]
        base=labels[i,""]
        assert sorted(base)==sorted(cuts[i]["kept"]) and all(q[i]["source"]==src for q in req.values())
        witness={t:core(i,t,pair) for t,pair in base.items()}
        choices={"":list(base)}
        rule=""
        if src in ROLES:
            rule=eligibility(src,req["5.0"][i]["prompt"])
            assert rule==eligibility(src,req["4.6"][i]["prompt"])
        for u in ROLES.get(src,()):
            choices[u]=list(labels[i,u])
            change=set(choices[u])-set(base)
            assert set(choices[u])==set(base)|change and change<={u}
            if change:witness[u]=one(i,src,u)
        items[i]=dict(source=src,operation=row["family"],prompts={v:q[i]["prompt"] for v,q in req.items()},
                      sql=refs[i]["sql"],short=cuts[i]["sql"],named=cuts[i]["named"],choices=choices,
                      rule=rule,witness=witness)
    assert len(items)==400 and sum(len(e["witness"]) for e in items.values())==1116
    assert items["q075"]["witness"]["drivers"]["left"][0]["segment"]=="Vale"
    assert items["q075"]["witness"]["drivers"]["right"][0]["segment"]=="Slate"
    dataset=dict(items=items,guides={v:(p/"GUIDE.md").read_text() for v,p in folders.items()},
                 schema=SCHEMA,rules=json.loads((latest/"contract.json").read_text()))
    html=Path(__file__).with_name("witness.html").read_text()
    assert html.count("@DATA@")==1
    raw=json.dumps(dataset,ensure_ascii=False,separators=(",",":"),allow_nan=False,default=lambda x:x.isoformat()).replace("<","\\u003c")
    dest=BASE/"output/TabTS-witnesses-5.0-local.html"
    dest.write_text(html.replace("@DATA@",raw))
    print(dest.name,len(items),dest.stat().st_size)

if __name__=="__main__":
    assert __debug__
    build()
