"""Repeat the affected and stable questions on complete reversals of all three relations."""
from argparse import ArgumentParser
from contextlib import closing
from pathlib import Path
import json
import sqlite3

from grounding.wiki import corpus,normalize,where
from states.archive import read,save,encode
from . import budget,generate
from .limits import TABLE
from .reader import READERS,load_keys
from .source import OUT,typed,displayed,digest,forms

VERSIONS=("source","value0","value1")


def reversed_tables(k,x):
    tables=forms(x,k)
    return {"flip"+str(i):list(reversed(tables[v]))for i,v in enumerate(VERSIONS)}


def jobs():
    for i in range(3):
        for q in (0,1):
            yield "flip"+str(i),q,"display"


def check(source,split):
    n=0
    with corpus(source,split)as (db,tables,questions):
        for k in read(OUT/(split+"-keys.jsonl.gz")):
            meta=tables[k["table"]]
            x=typed(db,meta)
            pair=[questions[i]for i in k["indices"]]
            assert digest([meta["header"],displayed(x),[z["question"]for z in pair]])==k["input"]
            defs=",".join(f"col{i} "+{"text":"TEXT","real":"REAL"}[s]for i,s in enumerate(meta["types"]))
            params=",".join("?"for s in meta["types"])
            with closing(sqlite3.connect(":memory:"))as c:
                c.execute("CREATE TABLE w("+defs+")")
                for i,rows in enumerate(reversed_tables(k,x).values()):
                    c.execute("DELETE FROM w")
                    c.executemany(f"INSERT INTO w VALUES({params})",rows)
                    for q,z in enumerate(pair):
                        loc=len(x)-1-k["positions"][q]
                        j=k["column"]
                        expected=x[k["positions"][2 if i==q+1 else q]][j]
                        assert z["table_id"]==k["table"]and z["sql"]["sel"]==j and z["sql"]["agg"]==0
                        cond,args=where(normalize(meta,z["sql"]))
                        a=c.execute(f"SELECT rowid-1,col{j} FROM w"+cond,args).fetchall()
                        assert a==[(loc,rows[loc][j])]==[(loc,expected)]
                        n+=1
    assert n==6*dict(test=1193,dev=630)[split]
    print(split,n,"reversed SQL checks",flush=True)


def pack(dest,split,reader):
    folder=dest/(split+"-"+reader+"-extra")
    for k in read(OUT/(split+"-keys.jsonl.gz")):
        path=dest/"limits.json"if k["table"]==TABLE else folder/(k["uid"]+".json")
        item=json.loads(path.read_text())
        assert item["uid"]==k["uid"]and len(item["predictions"])==6
        yield item


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("home",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("split",choices=("test","dev"))
    p.add_argument("reader",choices=(*READERS,"limits","check","tapex"))
    p.add_argument("--models",type=Path)
    a=p.parse_args()
    a.dest.mkdir(exist_ok=True,parents=True)
    if a.reader=="check":
        check(a.home,a.split)
    elif a.models:
        if a.reader=="tapex":
            generate.layouts=reversed_tables
            generate.jobs=jobs
            generate.run(a.home,a.dest,a.split,a.models,False)
        else:
            budget.layouts=reversed_tables
            if a.reader=="limits":
                (k,t),=[(k,t)for k,t in load_keys(a.home,a.split)if k["table"]==TABLE]
                out=budget.exceeding(k,t,a.models)
                assert len(out["predictions"])==6
                with (a.dest/"limits.json").open("x")as f:
                    f.write(encode(out))
            else:
                budget.entries=lambda split,home,seed:load_keys(home,split)
                budget.record(a.home,a.dest,a.split,a.reader,a.models)
    else:
        assert a.reader in (*READERS,"tapex")
        seq=generate.masked(a.home,a.dest,a.split)if a.reader=="tapex"else pack(a.dest,a.split,a.reader)
        save(a.dest/(a.split+"-"+a.reader+"-flip.jsonl.gz"),seq)
