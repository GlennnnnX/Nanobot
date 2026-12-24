"""A third, unrepeated donor and a content-independent shuffle on every eligible table."""
from argparse import ArgumentParser
from contextlib import closing
from pathlib import Path
from time import monotonic
import json
import sqlite3

from grounding.wiki import corpus,normalize,where
from states.archive import save,read,encode
from .challenge import renew
from .reader import load_keys,model_path,READERS
from .source import OUT,forms,digest,typed,displayed
from .limits import TABLE

EXPECTED=dict(test=1089,dev=567)


def next_edit(k):
    alt=renew(k,107)
    if alt is None:
        return
    col=k["column"]
    used={k["ranks"][i][col]for i in k["positions"]+[alt["positions"][2]]}
    assert len(used)==4
    ids=range(len(k["ranks"]))
    spare=[i for i in ids if k["ranks"][i][col]not in used]
    if spare:
        donor=min(spare,key=lambda i:digest(["next",137,k["uid"],i]))
        order=sorted(ids,key=lambda i:digest(["shuffle",139,k["uid"],i]))
        return dict(k,positions=k["positions"][:2]+[donor],shuffle=order)


def entries(split,home=None):
    count=0
    data=load_keys(home,split)if home else ((k,None)for k in read(OUT/(split+"-keys.jsonl.gz")))
    for k,t in data:
        edit=next_edit(k)
        if edit:
            yield edit,t
            count+=1
    assert count==EXPECTED[split]


def views(k,t):
    data=forms(t,k)
    for v in ("source","value0","value1"):
        if v!="source":
            yield v,data[v]
        yield ("order"if v=="source"else "move"+v[-1]),[data[v][i]for i in k["shuffle"]]


def target(k,v,q):
    row=k["positions"][q]
    return (row if v.startswith("value")else k["shuffle"].index(row)),k["column"]


def check(source,split):
    n=0
    with corpus(source,split)as (db,tables,questions):
        for k,_ in entries(split):
            meta=tables[k["table"]]
            x=typed(db,meta)
            pair=[questions[i]for i in k["indices"]]
            assert digest([meta["header"],displayed(x),[z["question"]for z in pair]])==k["input"]
            defs=",".join(f"col{i} "+{"text":"TEXT","real":"REAL"}[s]for i,s in enumerate(meta["types"]))
            params=",".join("?"for s in meta["types"])
            with closing(sqlite3.connect(":memory:"))as c:
                c.execute("CREATE TABLE w("+defs+")")
                for v,rows in views(k,x):
                    c.execute("DELETE FROM w")
                    c.executemany(f"INSERT INTO w VALUES({params})",rows)
                    for q,z in enumerate(pair):
                        i,j=target(k,v,q)
                        u=k["positions"][2 if v.endswith(str(q))else q]
                        assert z["table_id"]==k["table"]and z["sql"]["sel"]==j and z["sql"]["agg"]==0
                        condition,args=where(normalize(meta,z["sql"]))
                        answer=c.execute(f"SELECT rowid-1,col{j} FROM w"+condition,args).fetchall()
                        assert answer==[(i,rows[i][j])]==[(i,x[u][j])]
                        n+=1
    assert n==10*EXPECTED[split]
    print(split,n,"later answers verified",flush=True)


def run(home,dest,split,reader,models):
    from dialogue.model import engine
    start=monotonic()
    tables={}
    if reader=="limits":
        import pandas as pd
        from transformers import TapasTokenizer
        tok=TapasTokenizer.from_pretrained(model_path(models,"wiki"),local_files_only=True)
        def infer(name,order,text,prior):
            t=tables[name]
            seq=tok(table=pd.DataFrame(t["rows"],columns=t["header"]),queries=text,
                    truncation="drop_rows_to_fit",max_length=512)["token_type_ids"]
            peak=max(max(z[4:6])for z in seq)
            assert peak>=256
            print("peak",peak,flush=True)
            return [],peak,len(seq)
    else:
        infer=engine(model_path(models,reader),tables)
    folder=dest/(split+"-"+reader+"-future")
    folder.mkdir(parents=True,exist_ok=True)
    for n,(k,t)in enumerate(entries(split,home),1):
        path=folder/(k["uid"]+".json")
        if path.exists()or (k["table"]==TABLE)!=(reader=="limits"):
            continue
        pred=[]
        order=tuple(range(len(t["rows"])))
        for v,rows in views(k,t["rows"]):
            name=k["uid"]+"-"+v
            tables[name]=dict(header=t["header"],rows=rows)
            for q,text in enumerate(t["questions"]):
                cells,seen,length=infer(name,order,text,frozenset())
                pred.append(dict(view=v,q=q,cells=cells,tokens=length,peak=seen if reader=="limits"else 0))
        tables.clear()
        tmp=path.with_suffix(".new")
        tmp.write_text(encode(dict(uid=k["uid"],predictions=pred)))
        tmp.replace(path)
        if n%50==0:
            print(reader,split,n,round(monotonic()-start,1),flush=True)
    print(reader,split,n,round(monotonic()-start,1),flush=True)


def pack(dest,split,reader):
    for k,_ in entries(split):
        folder=dest/(split+"-"+("limits"if k["table"]==TABLE else reader)+"-future")
        item=json.loads((folder/(k["uid"]+".json")).read_text())
        assert item["uid"]==k["uid"]and len(item["predictions"])==10
        yield item


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("home",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("split",choices=tuple(EXPECTED))
    p.add_argument("reader",choices=(*READERS,"limits","check"))
    p.add_argument("--models",type=Path)
    a=p.parse_args()
    if a.reader=="check":
        check(a.home,a.split)
    elif a.models:
        run(a.home,a.dest,a.split,a.reader,a.models)
    else:
        assert a.reader in READERS
        save(a.dest/(a.split+"-"+a.reader+"-future.jsonl.gz"),pack(a.dest,a.split,a.reader))
