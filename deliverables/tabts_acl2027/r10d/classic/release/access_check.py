"""Check constructive upper bounds independently of labels and full rows. Use CPython 3.11."""
from collections import Counter, defaultdict
from dataclasses import asdict
from operator import itemgetter
from pathlib import Path
import csv,json,sys

from access import DIRS,eligible,interpret,plan,solve
from canonical import typed
from domain import ROOT,OUT,SEEDS,compute,original,omit
from classic.simulate import SCHEMA
from classic.t3.coverage import oracle
from classic.t4.minimum import SUPPLEMENT,normalize
from classic.t4.questions import requests
from classic.t4.rational import Reader
from classic.t4.worlds import construct

def columns(src,t):
    return [k.split()[0] for k in SCHEMA[src][t].split(", ")]

def project(s,u,db):
    small={}
    for t,r in plan(s,u).items():
        names=columns(s.src,t)
        indices=[names.index(k)for k in r["columns"]]
        assert len(set(indices))==len(indices)>0
        if len(indices)==1:
            j,=indices
            small[t]=[(row[j],)for row in db[t]]
        else:
            small[t]=list(map(itemgetter(*indices),db[t]))
    return small

def invariant(s,u,reads):
    skipped={}
    for t in sorted(set(SCHEMA[s.src])-set(reads)):
        if t=="results":
            assert s.op=="coverage_gap_detection"and s.field=="position gain"
            why="A qualifying key has one result. The two keys agree on race, driver and team. Count qualifying keys."
        elif t=="qualifying":
            why="Retain results regardless of their grid. No grid rank is consumed."
        elif t in ("articles","customers","constructors","drivers"):
            if t in eligible(s):
                assert u!=t
                why="Total unique parent. Matching does not filter or multiply facts. No parent attribute enters the answer."
            else:
                why="No membership test for this parent. It supplies no consumed attribute."
        elif t in ("appearance","merchandising","product_taxonomy"):
            why="This category is unused. A unique parent cannot multiply a matched purchase."
        else:
            why="This log contributes no retained count, predicate, grouping, value or flag. It can be empty."
        skipped[t]=why
    return skipped

def generate():
    proofs={(r["id"],r["directory"]):r["proofs"]for r in map(json.loads,(OUT/"canonical.jsonl").read_text().splitlines())}
    assert len(proofs)==666
    tasks={q["id"]:q for q in requests(ROOT/"requests.jsonl")}
    base={r["id"]:r for r in map(json.loads,(ROOT/"audit/minimum.jsonl").read_text().splitlines())}
    results={}
    specs={}
    for row in csv.DictReader((ROOT/"inventory.csv").read_text().splitlines()):
        i,src=row["id"],row["source"]
        q=tasks[i]
        s=interpret(q["source"],q["prompt"])
        specs[i]=s
        assert s.src==src and not s.uid and s.op==row["family"]
        for u in ("",*DIRS.get(src,())):
            reads=plan(s,u)
            for t,v in reads.items():
                assert set(v["columns"])<=set(columns(src,t))and v["columns"]
            assert reads.keys()==proofs[i,u].keys(),(i,u)
            if not u:assert sorted(reads)==sorted(base[i]["tables"])
            d={k:v for k,v in asdict(s).items()if k!="uid"}
            results[i,u]=dict(id=i,prompt=q["prompt"],parse=d,sql_group=row["sql_group"],
                answer_group=row["answer_group"],uncovered=u,eligibility=list(eligible(s))if u else [],
                read=reads,omitted=invariant(s,u,reads),witness=proofs[i,u])
    assert results.keys()==proofs.keys()
    a=[r for (i,u),r in results.items()if not u]
    assert len(a)==400 and sum(len(r["read"])for r in a)==1010
    assert sum(len(r["omitted"])for r in a)==722
    fixed=changed=added=0
    for i,s in specs.items():
        if s.src not in DIRS:continue
        k=results[i,""]["read"].keys()
        x,y=(results[i,t]["read"].keys() for t in DIRS[s.src])
        assert x&y==k
        fixed+=int(x==y)
        changed+=int(x!=y)
        added+=len(x^y)
    assert (changed,fixed,added)==(106,27,106)
    data="".join(json.dumps(v,ensure_ascii=False,sort_keys=True,default=str)+"\n"for v in results.values())
    return data,specs

def compare(s,u,db,full,where):
    visible={t:db[t]for t in plan(s,u)}
    answer=solve(s,u,project(s,u,visible))
    assert answer==full,(where,s,u,answer,full)

def core(specs,full):
    counts=Counter()
    for f in sorted((ROOT/"panels").glob("*.json")):
        panel=json.loads(f.read_text())
        src=panel["source"]
        if not full and (panel["seed"]!=11 or panel["family"]!="historical"):continue
        jobs=defaultdict(list)
        for n,x in enumerate(panel["points"]):
            changes=tuple(tuple(b.split("="))for b in x["changes"].split())
            jobs[changes].append((n,x))
        extras={(t,v)for k in jobs for t,v in k if v!="b1" and v not in SUPPLEMENT}
        bank=construct(src,panel["seed"],panel["family"],extras)
        versions={(t,v):typed(src,t,r)for t in bank for v,r in bank[t].items()}
        for changes,items in jobs.items():
            db={t:versions[t,dict(changes).get(t,"b0")]for t in bank}
            full_reader=Reader(db)
            for j,x in items:
                i=x["id"]
                s=specs[i]
                result=oracle(i,db)if i.startswith("c")else full_reader.solve(s)
                assert normalize(result)==normalize(x["answer"]),(f.name,j)
                compare(s,"",db,result,(i,f.name,j))
                counts[i]+=1
        print(f.name,sum(counts.values()),flush=True)
    assert counts.keys()==specs.keys()
    if full:assert sum(counts.values())==18860
    return sum(counts.values())

def policy(specs,full):
    n=0
    for src,dirs in DIRS.items():
        for seed in SEEDS if full else (11,):
            db={t:typed(src,t,r)for t,r in original(src,seed).items()}
            for u in dirs:
                for level,rows in omit(db[u],src,seed,u):
                    if not full and level not in ("full","20pct"):continue
                    d=dict(db,**{u:rows})
                    cache={}
                    for i,s in specs.items():
                        if s.src!=src:continue
                        result=compute(s,None,d,u,cache)
                        compare(s,u,d,result,(i,seed,level))
                        n+=1
                print(src,u,seed,n,flush=True)
    assert n==(6384 if full else 532)
    return n

def check(action,path):
    if not __debug__ or sys.version_info[:2]!=(3,11):raise SystemExit("Use CPython 3.11 without -O")
    cards,specs=generate()
    if action=="write":
        with path.open("x")as f:f.write(cards)
    else:
        assert cards==path.read_text()
        assert action in ("cards","quick","full")
        if action!="cards":
            full=action=="full"
            n=core(specs,full)
            m=policy(specs,full)
            print("Exact ordered replies:",n,m)
    print("Verified 400 base cards and 266 policy cards.")

if __name__=="__main__":check(sys.argv[1],Path(sys.argv[2]))
