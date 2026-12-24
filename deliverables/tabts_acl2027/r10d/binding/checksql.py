"""Rebuild each of the seven typed inputs from the external archive and run both queries."""
from argparse import ArgumentParser
from contextlib import closing
from pathlib import Path
import sqlite3

from grounding.wiki import corpus,normalize,where
from states.archive import read
from .reorder import layouts,gold
from .source import OUT,typed,displayed,digest


def check(source,split):
    total=0
    with corpus(source,split)as (db,tables,questions):
        for k in read(OUT/(split+"-keys.jsonl.gz")):
            meta=tables[k["table"]]
            records=typed(db,meta)
            pair=[questions[i]for i in k["indices"]]
            assert digest([meta["header"],displayed(records),[z["question"]for z in pair]])==k["input"]
            defs=",".join(f"col{i} "+{"text":"TEXT","real":"REAL"}[s]for i,s in enumerate(meta["types"]))
            params=",".join("?"for s in meta["types"])
            column=k["column"]
            with closing(sqlite3.connect(":memory:"))as conn:
                conn.execute("CREATE TABLE w("+defs+")")
                for view,rows in layouts(k,records).items():
                    conn.execute("DELETE FROM w")
                    conn.executemany(f"INSERT INTO w VALUES({params})",rows)
                    for q,z in enumerate(pair):
                        assert z["table_id"]==k["table"]and z["sql"]["sel"]==column and z["sql"]["agg"]==0
                        suffix,values=where(normalize(meta,z["sql"]))
                        result=conn.execute(f"SELECT rowid-1,col{column} FROM w"+suffix,values).fetchall()
                        i,j=gold(k,view,q)
                        changed=view in ("value"+str(q),"move"+str(q))
                        previous=k["positions"][2 if changed else q]
                        assert result==[(i,records[previous][j])]==[(i,rows[i][j])]
                        total+=1
    assert total==14*dict(train=4361,dev=630,test=1193)[split]
    print(split,total,"typed SQL answers and locations checked",flush=True)


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path,help="Local folder containing wiki.tar.bz2")
    source=p.parse_args().source
    for part in ("test","dev","train"):
        check(source,part)
