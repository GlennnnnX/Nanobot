"""Unedited Spider training references. All writes are rolled back on in-memory copies."""
from collections import Counter,defaultdict
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from random import Random
from zipfile import ZipFile
import sqlite3,re
import duckdb

from relcheck.reduce import inspector
from relcheck.catalog import integrity
from classic.natural.execute import CALENDAR,digest
from classic.universe.functions import save
from exportqa.evidence import columns,restore,result
from transfer.copies import connect,ident

ROOT=Path(__file__).resolve().parents[1]
INPUT=ROOT/"work.nosync"
OUT=ROOT/"results/nativejoins"
LOSS=[(9403,"fifth"),(9403,"one"),(9413,"fifth"),(9431,"fifth")]

def read():
    for line in (ROOT/"nativejoins/plan.sha256").read_text().splitlines():
        d,p=line.split("  ")
        assert sha256((ROOT/p).read_bytes()).hexdigest()==d,p
    path=INPUT/"nativejoins/train.parquet"
    archive=INPUT/"qt/db-content.zip"
    assert sha256(path.read_bytes()).hexdigest()=="cb4b681558f6f8f428e516fb94c5a1cb19c5a0a0c153c0618c8cc4a28115d4cb"
    assert sha256(archive.read_bytes()).hexdigest()=="eae9f9d5fcd76d91f01d6bc80416266c2e01459c04ae4f2491cadae4af497505"
    with closing(duckdb.connect(config=dict(threads=1,autoinstall_known_extensions=False,
                                         autoload_known_extensions=False)))as db:
        data=db.execute("SELECT db_id,question,query FROM read_parquet(?,file_row_number=true) ORDER BY file_row_number",[str(path)]).fetchall()
    grouped=defaultdict(list)
    for j,(name,text,q)in enumerate(data):grouped[name].append((j,text,q))
    assert len(data)==7000 and len(grouped)==140
    return archive,grouped

def shuffled(db,name,t,k,seed):
    if {"oid","rowid","_rowid_"}&{a[1].lower()for a in columns(db,t)}:return []
    try:
        ids=[x for x, in db.execute(f"SELECT rowid FROM {ident(t)} WHERE {ident(k)} IS NOT NULL ORDER BY rowid")]
    except sqlite3.Error:return []
    Random(f"native/{name}/{t}/{k}/{seed}").shuffle(ids)
    return ids

def changed(a,b):
    ok=b["status"]=="ok"
    return dict(status=b["status"],old=a["n"],new=b["n"]if ok else "",
                changed=int(ok and a["exact"]!=b["exact"]and a["rounded"]!=b["rounded"]),
                same=int(ok and a["exact"]==b["exact"]))

def interventions(db,name,t,k,queries,cache,sql,clean):
    names,inputs=queries
    parent=ident(t)
    for seed,size in LOSS:
        ids=shuffled(db,name,t,k,seed)
        lost=ids[:1 if size=="one"else (len(ids)+4)//5]
        if not lost:continue
        with restore(db):
            prev=db.total_changes
            db.executemany(f"DELETE FROM {parent} WHERE rowid=?",[(j,)for j in lost])
            assert db.total_changes-prev==len(lost)
            for d in sorted(inputs):
                r=result(db,names,sql[d])
                yield dict(db=name,parent=t,pk=k,sql=d,seed=seed,edit=size,n=len(ids),affected=len(lost),
                           **changed(cache[d],r))
    if not clean:return
    ids=shuffled(db,name,t,k,9437)
    if len(ids)<2:return
    with restore(db):
        # Rotate the unique keys among the existing payloads in SQL. No Python conversion of values.
        fields=[a[1]for a in columns(db,t)]
        terms=", ".join(("b"if f.lower()==k else "a")+"."+ident(f)for f in fields)
        try:
            db.execute("CREATE TEMP TABLE _tabts_rotation(x INTEGER PRIMARY KEY,y INTEGER)")
            db.executemany("INSERT INTO temp._tabts_rotation VALUES(?,?)",zip(ids,ids[1:]+ids[:1]))
            db.execute(f"""CREATE TEMP TABLE _tabts_rows AS SELECT {terms} FROM main.{parent} AS a
                JOIN temp._tabts_rotation AS r ON a.rowid=r.x JOIN main.{parent} AS b ON b.rowid=r.y""")
            prev=db.total_changes
            db.execute(f"DELETE FROM main.{parent} WHERE {ident(k)} IS NOT NULL")
            db.execute(f"INSERT INTO main.{parent} SELECT * FROM temp._tabts_rows")
            assert db.total_changes-prev==2*len(ids)
            status=integrity(db)
        except sqlite3.Error:status="rotate"
        for d in sorted(x for x in cache if cache[x]["status"]=="ok"and t in cache[x]["tables"]):
            r=result(db,names,sql[d])if status=="ok"else dict(status=status)
            yield dict(db=name,parent=t,pk=k,sql=d,seed=9437,edit="rotate",n=len(ids),affected=len(ids),
                       **changed(cache[d],r))

def audit(db,name,records):
    db.execute("PRAGMA foreign_keys=OFF")
    db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED,0)
    health=integrity(db)
    names,plans=inspector(db)
    sql={digest(q):q for _,_,q in records}
    cache={d:result(db,names,q)for d,q in sql.items()}
    screen={}
    alternatives=[]
    candidates=defaultdict(set)
    for d,q in sql.items():
        old=cache[d]
        if old["status"]!="ok":
            screen[d]="skip"
            continue
        screen[d],options=plans(q)
        for v,reduced in options:
            t=v["parent"]
            status="no-reduction"
            if reduced:
                r=result(db,names,reduced)
                status=r["status"]
                if status=="ok":
                    if t in r["tables"]:status="still-read"
                    elif t not in old["tables"]:status="unused"
                    elif r["exact"]!=old["exact"]:status="different"
                    else:candidates[t,v["pk"]].add(d)
            alternatives.append(dict(db=name,sql=d,health=health,**v,reduced=status))
    inventory=[]
    for j,text,q in records:
        d=digest(q)
        a=cache[d]
        inventory.append(dict(id=j,db=name,sql=d,calendar=int(bool(CALENDAR.search(text))),
            limit=int(bool(re.search(r"\b(limit|offset)\b",q,re.I))),health=health,status=a["status"],screen=screen[d],
            read=" ".join(a["tables"]),n=a.get("n","")))
    effects=[]
    for (t,k),queries in sorted(candidates.items()):
        effects.extend(interventions(db,name,t,k,(names,queries),cache,sql,health=="ok"))
    return inventory,alternatives,effects

def main():
    archive,groups=read()
    out=[[],[],[]]
    with ZipFile(archive)as z:
        for name,items in sorted(groups.items()):
            key=f"db-content/database/{name}/{name}.sqlite"
            if key not in z.namelist():
                for j,text,q in items:
                    out[0].append(dict(id=j,db=name,sql=digest(q),calendar=int(bool(CALENDAR.search(text))),
                        limit=int(bool(re.search(r"\b(limit|offset)\b",q,re.I))),health="absent",status="absent",screen="skip",read="",n=""))
                continue
            with closing(connect(z.read(key)))as db:
                parts=audit(db,name,items)
            for block,extra in zip(out,parts):block.extend(extra)
            print(name,*map(len,out),flush=True)
    assert sorted(r["id"]for r in out[0])==list(range(7000))
    OUT.mkdir(exist_ok=True,parents=True)
    for name,rows in zip(("inventory","alternatives","effects"),out):save(OUT/(name+".csv"),rows)
    print(Counter(r["status"]for r in out[0]))

if __name__=="__main__":main()
