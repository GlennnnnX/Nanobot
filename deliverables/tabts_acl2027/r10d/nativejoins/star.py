"""Complete-set certificates for the executable count/projection fragment, including failed attempts."""
from collections import Counter
from contextlib import closing
from hashlib import sha256
from zipfile import ZipFile
import csv,sqlite3

from .check import ROOT,OUT,read,shuffled,restore,columns,ident,digest,connect,integrity,save
from .count import Unsupported,require,compiler,records
from alignmenttest.source import schema
from relcheck.timed import stable
from classic.natural.execute import signature

def same_ref(db,names,sql,p,u=""):
    status,out,used=stable(db,names,sql)
    require(status=="ok",status)
    require(used=={p.fact,*p.dimensions},"read")
    data={t:records(db,t)for t in sorted(used)}
    for t,(k,f)in p.dimensions.items():
        keys={v[k]:type(v[k]) for v in data[t] if v[k]is not None}
        for r in data[p.fact]:
            if r[f] is None:continue
            if t==u and r[f]not in keys:continue
            require(keys.get(r[f])is type(r[f]),"typed")
    require(p.execute(data)==out,"interpreter")
    reduced={t:data[t]for t in p.label(u)}
    assert p.execute(reduced)==out
    return out

def empty(db,names,p):
    # Keep all ancestors needed by queried relations and no other descendants.
    keep={p.fact,*p.dimensions}
    while True:
        nxt=keep|{r[2].lower()for t in keep for r in db.execute(f"PRAGMA foreign_key_list({ident(t)})")}
        if nxt==keep:break
        keep=nxt
    for t in sorted(names.keys()-keep):db.execute("DELETE FROM "+ident(t))

def rotate(db,name,t,k):
    ids=shuffled(db,name,t,k,9437)
    require(len(ids)>1,"small")
    # Maintain the multiset of all non-key payloads.
    values=[r[1]for r in columns(db,t)]
    cols=",".join(("b"if x.lower()==k else "a")+"."+ident(x)for x in values)
    db.execute("CREATE TEMP TABLE _tabts_keys(x INTEGER PRIMARY KEY,y INTEGER)")
    db.executemany("INSERT INTO temp._tabts_keys VALUES(?,?)",zip(ids,ids[1:]+ids[:1]))
    parent=ident(t)
    db.execute(f"""CREATE TEMP TABLE _tabts_tmp AS SELECT {cols} FROM main.{parent} a
        JOIN temp._tabts_keys z ON z.x=a.rowid JOIN main.{parent} b ON z.y=b.rowid""")
    db.execute(f"DELETE FROM main.{parent} WHERE {ident(k)} IS NOT NULL")
    db.execute(f"INSERT INTO main.{parent} SELECT * FROM temp._tabts_tmp")

def shift(db,t,k):
    value=ident(k)
    db.execute(f"""UPDATE {ident(t)} SET {value}=CASE typeof({value})
        WHEN 'text' THEN 'Alt '||{value} WHEN 'integer' THEN {value}+10000
        WHEN 'real' THEN {value}+10000.0 ELSE {value} END""")

def modify(db,names,name,t,p,sql,before,action):
    with restore(db):
        u=""
        if action=="empty":
            empty(db,names,p)
            require(integrity(db)=="ok","closure")
            require(same_ref(db,names,sql,p)==before,"closure-result")
            db.execute("DELETE FROM "+ident(t))
        elif action=="rotate":rotate(db,name,t,p.dimensions[t][0])
        elif action.startswith("shift "):shift(db,t,action[6:])
        else:
            u=t
            k=p.dimensions[t][0]
            if action=="fifth":
                ids=shuffled(db,name,t,k,9403)
                lost=ids[:(len(ids)+4)//5]
                db.executemany(f"DELETE FROM {ident(t)} WHERE rowid=?",[(i,)for i in lost])
            else:
                assert action=="all"
                db.execute("DELETE FROM "+ident(t))
        if not u:require(integrity(db)=="ok","integrity")
        else:
            require(db.execute("PRAGMA quick_check").fetchone()==("ok",),"integrity")
            require(all(row[2].lower()==u for row in db.execute("PRAGMA foreign_key_check")),"other-key")
        return same_ref(db,names,sql,p,u)

def tests(db,names,name,p,sql,before):
    for t in sorted({p.fact,*p.dimensions}):
        if t==p.fact:actions=["empty"]
        elif t not in p.label():actions=["fifth","all"]
        else:
            fields=sorted({v[1]for v in p.projection+p.groups if v and v[0]==t and v[1]!=p.dimensions[t][0]})
            actions=["rotate"]+["shift "+k for k in fields]
        for action in actions:
            effect=""
            try:
                v=modify(db,names,name,t,p,sql,before,action)
                effect=sum(v.values())
                status="different" if v!=before and signature(v,True)!=signature(before,True)else "same"
            except Unsupported as e:status=str(e)
            except sqlite3.Error:status="sqlite"
            yield dict(db=name,sql=digest(sql),target=t,extra=int(t not in p.label()),edit=action,status=status,
                       before=sum(before.values()),after=effect)
            if status=="different":break

def run(db,name,items,health):
    db.execute("PRAGMA foreign_keys=OFF")
    db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED,0)
    assert integrity(db)==health
    names=schema(db)
    parse=compiler(db,names)
    screens=[]
    outcomes=[]
    conditions=[]
    multiplicity=Counter(q for j,text,q in items)
    for sql in sorted(multiplicity):
        d=digest(sql)
        screen=dict(db=name,sql=d,q=multiplicity[sql],status="ok",fact="",kept="",dimensions="",failed="")
        screens.append(screen)
        try:
            require(health=="ok","integrity")
            p=parse(sql)
            v=same_ref(db,names,sql,p)
        except Unsupported as e:
            screen["status"]=str(e)
            continue
        pairs=list(tests(db,names,name,p,sql,v))
        outcomes.extend(pairs)
        valid={x["target"]for x in pairs if x["status"]=="different"}
        base=p.label()
        screen.update(fact=p.fact,kept=" ".join(sorted(base)),dimensions=" ".join(sorted(p.dimensions)),
                      failed=" ".join(sorted(base-valid)))
        for u in sorted(p.dimensions):
            k=p.label(u)
            conditions.append(dict(db=name,sql=d,q=multiplicity[sql],uncovered=u,named=len(p.dimensions)+1,
                complete=" ".join(sorted(base)),relaxed=" ".join(sorted(k)),change=int(k!=base),
                complete_ok=int(base<=valid),certified=int(k<=valid)))
    return screens,outcomes,conditions

def main():
    for line in (ROOT/"nativejoins/star.sha256").read_text().splitlines():
        d,path=line.split("  ")
        assert sha256((ROOT/path).read_bytes()).hexdigest()==d
    archive,groups=read()
    with (OUT/"inventory.csv").open()as f:health={r["db"]:r["health"]for r in csv.DictReader(f)}
    results=[[],[],[]]
    with ZipFile(archive)as z:
        for name,items in sorted(groups.items()):
            with closing(connect(z.read(f"db-content/database/{name}/{name}.sqlite")))as db:
                data=run(db,name,items,health[name])
            for buf,new in zip(results,data,strict=True):buf.extend(new)
            print(name,*map(len,results),flush=True)
    assert sum(r["q"]for r in results[0])==7000
    print(Counter(v["status"]for v in results[0]))
    print(Counter((v["change"],v["certified"])for v in results[2]))
    for k,rows in zip(("screen","attempts","labels"),results):save(OUT/("star-"+k+".csv"),rows)

if __name__=="__main__":main()
