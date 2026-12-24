"""Re-execute both SQL and record programs. Keep discrepancies and omissions in the log."""
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import json,sys
import duckdb
from classic.t4.worlds import load
from classic.t4.compare import order,result
from classic.t4.minimum import digest
from classic.grade import grade
from domain import (BASE,ROOT,WORK,ROLES,SEEDS,queries,original,omit,required,guarded,compute)

def units(items,u):
    batches=defaultdict(dict)
    for i,(s,q,r,a,m) in items.items():
        batches[tuple(a["named"])][i,"full"]=r["sql"]
        chosen=tuple(sorted(set(a["kept"])|({u}&set(required(s)))))
        batches[chosen][i,"projection"]=guarded(s,a,u)
        if u in chosen and u not in a["kept"]:
            batches[tuple(a["kept"])][i,"without"]=a["sql"]
    return batches

def version(db,src,data,items,u,level,batches):
    state=[digest(t,src,data[t]).hex()for t in sorted(data)]
    records={i:{}for i in items}
    for side in ("ASC","DESC"):
        b=data if side=="ASC"else {t:r[::-1]for t,r in data.items()}
        cache={}
        for i,(s,q,r,a,m) in items.items():
            for mode in (False,True):
                val=compute(s,q,b,u,cache,mode)
                records[i][("restricted"if mode else "python")+side]=order(r,val)
        del cache
        for tables,sqls in batches.items():
            for t in data:
                if t not in tables:
                    db.execute(f"DROP VIEW IF EXISTS {t}")
                else:
                    name="v"+level if t==u else "base"
                    db.execute(f"CREATE OR REPLACE VIEW {t} AS SELECT * FROM {name}_{t} ORDER BY rowid {side}")
            for (i,mode),sql in sqls.items():
                records[i][mode+side]=result(db,items[i][2],sql)
    problems={}
    answers={}
    for i,tests in records.items():
        a=tests["fullASC"]
        if len(tests)not in (8,10):raise AssertionError((i,tests.keys()))
        if any(v!=a for k,v in tests.items()if not k.startswith("without")):
            problems[i]=tests
        without=tests.get("withoutASC",a)
        assert without==tests.get("withoutDESC",a)
        answers[i]=dict(value=a,drop=without,drops="withoutASC"in tests,
                        miss=not grade(dict(items[i][2],answer=a),without))
    return dict(rows=len(data[u]),state=state,answers=answers,problems=problems)

def run(src,seed,u):
    items=dict(queries(src))
    tables=original(src,seed)
    batches=units(items,u)
    variants=dict(omit(tables[u],src,seed,u))
    payload={t:{"base":rows}for t,rows in tables.items()}
    payload[u]={"v"+k:r for k,r in variants.items()}
    worlds={}
    seen={}
    with TemporaryDirectory()as folder,duckdb.connect(config={"threads":1,"python_enable_replacements":False})as db:
        load(db,Path(folder),src,payload)
        for level,rows in variants.items():
            key=digest(u,src,rows)
            if key not in seen:
                seen[key]=version(db,src,dict(tables,**{u:rows}),items,u,level,batches)
            worlds[level]=seen[key]
            base=worlds["full"]["answers"]
            for i,r in worlds[level]["answers"].items():
                if level=="full"and seed==11:assert r["value"]==order(items[i][2],items[i][2]["answer"])
                if r["drops"]:assert r["drop"]==base[i]["value"]
            print(seed,u,level,len(rows),len(worlds[level]["problems"]),"flags",flush=True)
    return dict(source=src,seed=seed,directory=u,tables=sorted(tables),worlds=worlds)

def main():
    assert __debug__ and sys.version_info[:2]==(3,11)and duckdb.__version__=="2.0.1"
    assert ROOT==BASE/"work.nosync/classic46/controller"
    here=Path(__file__).parent
    assert sha256((here/"protocol.md").read_bytes()).hexdigest()==(here/"protocol.sha256").read_text().split()[0]
    folder=WORK/"versions"
    folder.mkdir(exist_ok=True,parents=True)
    for seed in SEEDS:
        for src,dirs in ROLES.items():
            for u in dirs:
                path=folder/f"{seed}-{u}.json"
                if path.exists():continue
                data=run(src,seed,u)
                path.with_suffix(".part").write_text(json.dumps(data,allow_nan=False,sort_keys=True)+"\n")
                path.with_suffix(".part").replace(path)

if __name__=="__main__":main()
