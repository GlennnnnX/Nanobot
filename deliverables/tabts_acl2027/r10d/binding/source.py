"""Match pairs of direct WikiSQL questions and certify both positions under equivalent edits."""
from collections import Counter,defaultdict
from contextlib import closing
from hashlib import sha256
from itertools import combinations
from pathlib import Path
import re
import sqlite3
import unicodedata

from grounding.wiki import corpus,name,normalize,selected,column,where
from states.archive import encode,save
from study.summary import RESULTS,write_csv
from task.cli import read

OUT=RESULTS/"binding"
VIEWS=("source","value0","move0","value1","move1")


def digest(x):
    return sha256(encode(x).encode()).hexdigest()


def norm(s):
    return " ".join(re.findall(r"\w+",unicodedata.normalize("NFKC",s).casefold()))


def forms(rows,k):
    """Each move is the corresponding value exchange followed by a display reordering."""
    a,b,c=k["positions"]
    j=k["column"]
    result={"source":rows}
    for q,r in enumerate((a,b)):
        t=list(rows)
        t[c],t[r]=list(rows[c]),list(rows[r])
        t[c][j],t[r][j]=t[r][j],t[c][j]
        result["value"+str(q)]=t
        moved=list(t)
        moved[c],moved[r]=t[r],t[c]
        result["move"+str(q)]=moved
        assert Counter(map(tuple,t))==Counter(map(tuple,moved))
    return result


def target(k,view,q):
    return [k["positions"][2 if view=="move"+str(q)else q],k["column"]]


def typed(db,table):
    values=db.execute("SELECT rowid,* FROM "+name(table)+" ORDER BY rowid").fetchall()
    assert [p[0]for p in values]==list(range(1,len(values)+1))
    return [list(a[1:])for a in values]


def displayed(data):
    return [[""if x is None else str(x)for x in r]for r in data]


def verify(data,k,conds,types):
    cols=",".join(f"col{i} "+{"text":"TEXT","real":"REAL"}[t]for i,t in enumerate(types))
    with closing(sqlite3.connect(":memory:"))as db:
        db.execute("CREATE TABLE t("+cols+")")
        values=[]
        j=k["column"]
        for label,rows in forms(data,k).items():
            db.execute("DELETE FROM t")
            db.executemany("INSERT INTO t VALUES("+",".join("?"for _ in types)+")",rows)
            for q,c in enumerate(conds):
                r,_=target(k,label,q)
                w,args=where(c)
                pred=db.execute(f"SELECT rowid-1,col{j} FROM t"+w,args).fetchall()
                assert pred==[(r,rows[r][j])]
                expected=k["positions"][2 if label.endswith(str(q))else q]
                assert data[expected][j]==rows[r][j]
                values.append(str(pred[0][1]))
        assert len(set(values))==3


def lookup(db,t,z):
    sql=z["sql"]
    if sql["agg"]!=0:
        return "aggregate"
    j=sql["sel"]
    c=normalize(t,sql)
    if not c or any(i==j for i,o,v in c):
        return "condition"
    ids=selected(db,t,c)
    if len(ids)!=1:
        return "cardinality"
    x=column(db,t,j)
    if any(v is None or not str(v).strip()for v in x.values())or len(set(map(str,x.values())))<3:
        return "values"
    return j,next(iter(ids))-1,c


def pairs(db,tables,questions,split):
    flow=Counter(dict.fromkeys(("question","aggregate","values","cardinality","condition"),0))
    by=defaultdict(list)
    for i,z in enumerate(questions):
        tid=z["table_id"]
        r=lookup(db,tables[tid],z)
        if isinstance(r,str):
            flow[r]+=1
            continue
        j,pos,cond=r
        by[tid,j].append((i,pos,cond))
        flow["question"]+=1
    choices=defaultdict(list)
    for (tid,j),items in sorted(by.items()):
        if len(items)<2:
            continue
        values=column(db,tables[tid],j)
        for x,y in combinations(items,2):
            i,a,_=x
            l,b,_=y
            if a==b or str(values[a+1])==str(values[b+1]):
                continue
            if questions[i]["question"].casefold()==questions[l]["question"].casefold():
                continue
            identity=digest(["pair",67,split,tid,i,l])
            choices[tid].append((identity,j,x,y))
            flow["pair"]+=1
    assert len(choices)==dict(test=1193,dev=630,train=4361)[split]
    flow.update(tables=len(tables),questions=len(questions),retained=len(choices))
    return choices,flow


def records(db,tables,qs,choices,split,overlap):
    articles,matrices,wording,groups=overlap
    for tid in sorted(choices):
        uid,j,(i,a,u),(l,b,v)=min(choices[tid])
        t=tables[tid]
        x=typed(db,t)
        rows=displayed(x)
        questions=[qs[z]["question"]for z in (i,l)]
        spare=[r for r,y in enumerate(rows)if y[j] not in (rows[a][j],rows[b][j])]
        c=min(spare,key=lambda r:digest(["donor",83,uid,r]))
        head=t["header"]
        assert all(type(h)==str for h in head) and all(len(r)==len(head)for r in rows)
        same=sorted((p,o)for p,o,z in u)==sorted((p,o)for p,o,z in v)
        shared=int(bool({p for p,o,z in u}&{p for p,o,z in v}))
        rank={s:z for z,s in enumerate(sorted({s for r in rows for s in r}))}
        key=dict(uid=uid,split=split,table=tid,indices=[i,l],positions=[a,b,c],column=j,
                 pairs=len(choices[tid]),shared=shared,literal=int(same and len(set(u)-set(v))==1),
                 cluster=digest(["page",norm(t.get("page_title",""))or tid.rsplit("-",1)[0]])[:20],
                 unknown=int(not t.get("page_title")),article=int(norm(t.get("page_title",""))in articles),
                 group=int(tid.rsplit("-",1)[0]in groups),matrix=int(digest([head,rows])in matrices),
                 wording=int(any(norm(q)in wording for q in questions)),
                 ranks=[[rank[s]for s in r]for r in rows],input=digest([head,rows,questions]))
        verify(x,key,(u,v),t["types"])
        yield key,dict(header=head,rows=rows,questions=questions)


def make(folder,dest,keep=False):
    dest.mkdir(parents=True,exist_ok=True)
    articles=set()
    groups=set()
    matrices=set()
    wording=set()
    dialogue=RESULTS/"dialogue"
    ids=set()
    for x in read(dialogue/"train-tables.jsonl"):
        ids.add(x["table"])
        matrices.add(digest([x["header"],x["rows"]]))
    articles.update(norm(x["title"])for x in read(dialogue/"articles.jsonl")if x["table"]in ids)
    wording.update(norm(q)for x in read(dialogue/"train-queries.jsonl")for q in x["questions"])
    flow=[]
    for split in ("train","dev","test"):
        with corpus(folder,split)as (db,tables,qs):
            choices,counts=pairs(db,tables,qs,split)
            print(split,counts,flush=True)
            keys=[]
            texts=[]
            for k,t in records(db,tables,qs,choices,split,(articles,matrices,wording,groups)):
                keys.append(k)
                if keep:
                    texts.append(dict(uid=k["uid"],**t))
            save(dest/(split+"-keys.jsonl.gz"),keys)
            if keep:
                save(dest/(split+"-inputs.jsonl.gz"),texts)
            print("sizes",max(len(k["ranks"])for k in keys),max(len(k["ranks"][0])for k in keys),flush=True)
            flow.append(dict(split=split,**counts,**{k+"_pairs":sum(x[k] for x in keys)for k in
                ("shared","literal","article","unknown","group","matrix","wording")}))
            if split=="train":
                articles.update(norm(t["page_title"])for t in tables.values()if t.get("page_title"))
                groups.update(tid.rsplit("-",1)[0]for tid in tables)
                matrices.update(digest([t["header"],displayed(typed(db,t))])for t in tables.values())
                wording.update(norm(x["question"])for x in qs)
    write_csv(dest/"flow.csv",flow)


if __name__=="__main__":
    from argparse import ArgumentParser
    p=ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path,help="folder containing the pinned wiki.tar.bz2")
    p.add_argument("dest",type=Path)
    p.add_argument("--keep-inputs",action="store_true")
    a=p.parse_args()
    make(a.source,a.dest,a.keep_inputs)
