"""Calendar-cued unmodified BIRD SQL. Run only on temporary copies of pinned files."""
from collections import Counter,defaultdict
from contextlib import closing,contextmanager
from datetime import date
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json,re,shutil,sqlite3
from .check import CALENDAR,shuffled,changed,columns,restore,ident,result,inspector,integrity,digest,save,INPUT,OUT,ROOT

def checked(path,h):
    with path.open("rb")as f:assert file_digest(f,"sha256").hexdigest()==h,path

def lists():
    source=INPUT/"holdout_sql"
    for line in (ROOT/"generalize/transfer_inputs.sha256").read_text().splitlines():
        h,k=line.split("  ")
        checked(source/k,h)
    checked(INPUT/"public/dev.json","ffd8018378ddb1a8794753e0a31cfc81862ff7318a5184c22f3dc4ce03a03feb")
    checked(INPUT/"bird/minidev.zip","cc48ba16838204e4e214512030cb572eeb5f7bcdd999bae4b9b6ff12ec13b92f")
    dev=json.loads((INPUT/"public/dev.json").read_bytes())
    assert [r["question_id"]for r in dev]==list(range(1534))
    yield "dev",dev
    train=list(map(json.loads,(source/"train.jsonl").read_bytes().splitlines()))
    assert len(train)==6601
    yield "train",train

@contextmanager
def database(split,name):
    with TemporaryDirectory()as tmp:
        path=Path(tmp)/"copy.sqlite"
        if split=="dev":
            key=f"minidev/MINIDEV/dev_databases/{name}/{name}.sqlite"
            with ZipFile(INPUT/"bird/minidev.zip")as z,z.open(key)as f,path.open("wb")as out:
                shutil.copyfileobj(f,out,1<<20)
        else:
            source=INPUT/"holdout_sql"/(name+".sqlite")
            allowed={line.split("  ",1)[1] for line in (ROOT/"generalize/transfer_inputs.sha256").read_text().splitlines()}
            if source.name not in allowed or source.stat().st_size>512*(1<<20):
                yield None
                return
            shutil.copyfile(source,path)
        with closing(sqlite3.connect(path,cached_statements=0))as db:
            db.executescript("""PRAGMA trusted_schema=OFF; PRAGMA foreign_keys=OFF;
                PRAGMA journal_mode=MEMORY; PRAGMA cache_size=-65536; PRAGMA synchronous=OFF;""")
            db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED,0)
            assert not db.execute("""SELECT 1 FROM sqlite_schema WHERE type IN ('view','trigger')
                                 OR upper(sql) LIKE '%CREATE VIRTUAL TABLE%'""").fetchone()
            yield db

class Reads:
    """Record columns without modifying the existing authorizer decisions."""
    def __init__(self,db):
        self.db=db
        self.fields=set()
    def __getattr__(self,k):return getattr(self.db,k)
    def set_authorizer(self,fn):
        def read(op,t,k,b,o):
            allow=fn(op,t,k,b,o)
            if allow==sqlite3.SQLITE_OK and op==sqlite3.SQLITE_READ and k:
                self.fields.add((t.lower(),k.lower()))
            return allow
        return self.db.set_authorizer(read if fn else None)

def blocked(db,names):
    locked=set()
    for t in names:
        for _,k,_,_,_,pk in columns(db,t):
            if pk:locked.add((t,k.lower()))
        for r in db.execute("PRAGMA foreign_key_list("+ident(t)+")"):
            locked.add((t,r[3].lower()))
            if r[4]:locked.add((r[2].lower(),r[4].lower()))
        for r in db.execute("PRAGMA index_list("+ident(t)+")"):
            if r[2]:
                for _,_,k in db.execute("PRAGMA index_info("+ident(r[1])+")"):
                    if k:locked.add((t,k.lower()))
    return locked

def stamp(k,x):
    s=str(x)
    if re.fullmatch(r"(?:1[6-9]\d\d|20\d\d)",s) and re.search("year|(^|_)yr($|_)",k):
        return "year"
    if re.match(r"^\d{4}-\d\d-\d\d(?:[ T]|$)",s):
        try:date.fromisoformat(s[:10])
        except ValueError:return None
        return "day"
    return None

def rotation(db,t,k,locked):
    if (t,k)in locked:return "key",[]
    if {"rowid","_rowid_","oid"}&{r[1].lower()for r in columns(db,t)}:return "identifier",[]
    tab=ident(t)
    if db.execute("SELECT COUNT(*) FROM "+tab).fetchone()[0]>200000:return "large",[]
    q=f"SELECT rowid,{ident(k)} FROM {tab} WHERE {ident(k)} IS NOT NULL ORDER BY rowid"
    try:
        rows=db.execute(q)
        first=next(rows,None)
        if not first or not (unit:=stamp(k,first[1])):return "format",[]
        values=[first]
        for r in rows:
            if type(r[1])is not type(first[1])or stamp(k,r[1])!=unit:return "mixed",[]
            values.append(r)
    except sqlite3.Error:return "unreadable",[]
    if len({str(v)[:10]for _,v in values})<2:return "fixed",[]
    mid=len(values)//2
    edits=[(v,key)for (key,_),(_,v)in zip(values,values[mid:]+values[:mid])]
    n=db.total_changes
    db.executemany(f"UPDATE {tab} SET {ident(k)}=? WHERE rowid=?",edits)
    assert db.total_changes-n==len(edits)
    assert [(key,type(v),v)for key,v in db.execute(q)]==[(key,type(v),v)for v,key in edits]
    return unit,edits

def rotate(db,names,inputs,programs):
    locked=blocked(db,names)
    for (t,k),ids in sorted(inputs.items()):
        with restore(db):
            try:
                u,edits=rotation(db,t,k,locked)
                if edits and integrity(db)!="ok":u,edits="integrity",[]
            except sqlite3.IntegrityError:u,edits="constraint",[]
            for d in sorted(ids):
                sql,ref=programs[d]
                after=result(db,names,sql)if edits else dict(status="skip")
                yield dict(sql=d,table=t,field=k,kind=u,n=len(edits),**changed(ref,after))

def partial(db,names,name,d,sql,ref,v,alt):
    t,k=v["parent"],v["pk"]
    info=dict(sql=d,parent=t,pk=k,child=v["child"],fk=v["fk"],substitution=v["substitution"])
    red=result(db,names,alt)
    if red["status"]!="ok" or set(red["tables"])!=set(ref["tables"])-{t}or red["exact"]!=ref["exact"]:
        yield dict(**info,edit="reduction",status="unresolved",old=ref["n"],new="",changed=0,same=0)
        return
    ids=shuffled(db,name,t,k,9403)
    assert ids
    for action,rows in (("fifth",ids[:(len(ids)+4)//5]),("all",ids)):
        with restore(db):
            n=db.total_changes
            db.executemany(f"DELETE FROM {ident(t)} WHERE rowid=?",[(j,)for j in rows])
            assert db.total_changes-n==len(rows)
            assert db.execute("PRAGMA quick_check").fetchone()==("ok",)
            assert all(r[2].lower()==t for r in db.execute("PRAGMA foreign_key_check"))
            assert result(db,names,alt)==red
            yield dict(**info,edit=action,**changed(ref,result(db,names,sql)))

def run():
    inventory=[]
    times=[]
    parents=[]
    for split,rows in lists():
        by=defaultdict(list)
        for i,row in enumerate(rows):
            sql=row["SQL"]
            cue=int(bool(CALENDAR.search(row["question"])))
            limited=int(bool(re.search(r"\b(?:limit|offset)\b",sql,re.I)))
            x=dict(split=split,id=i,db=row["db_id"],sql=digest(sql),cue=cue,limited=limited,
                   health="",status="no_cue",tables="",eligible=0,screen="")
            inventory.append(x)
            if cue:by[row["db_id"]].append((x,sql))
        for name,part in sorted(by.items()):
            print(split,name,len(part),len(times),len(parents),flush=True)
            with database(split,name)as db:
                if db is None:
                    for x,_ in part:x.update(status="unavailable")
                    continue
                health=integrity(db)
                names,inspect=inspector(db)
                programs={}
                fields=defaultdict(set)
                seen={}
                meta=dict(split=split,db=name)
                for x,sql in part:
                    d=x["sql"]
                    if d in seen:
                        other=seen[d]
                        x.update({k:v for k,v in other.items()if k!="id"})
                        continue
                    seen[d]=x
                    trace=Reads(db)
                    ref=result(trace,names,sql)
                    x.update(health=health,status=ref["status"],tables=len(ref["tables"]))
                    if health!="ok"or ref["status"]!="ok"or x["tables"]<2 or x["limited"]:continue
                    x["eligible"]=1
                    programs[d]=sql,ref
                    for pair in trace.fields:fields[pair].add(d)
                    x["screen"],options=inspect(sql)
                    for v,alt in options:
                        if alt and v["declared"]and v["decl_unique"]and not v["limited"]:
                            parents.extend({**meta,**z}for z in partial(db,names,name,d,sql,ref,v,alt))
                if fields:times.extend({**meta,**z}for z in rotate(db,names,fields,programs))
    for name,data in (("inventory",inventory),("dates",times),("coverage",parents)):
        print(name,len(data))
        if data:save(OUT/("calendar-"+name+".csv"),data)
if __name__=="__main__":
    assert __debug__
    run()
