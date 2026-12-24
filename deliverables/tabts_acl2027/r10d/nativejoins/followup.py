"""Post-screen checks for the initially unresolved antecedents. Retain every earlier failure."""
from collections import Counter
from contextlib import closing
from hashlib import sha256
from zipfile import ZipFile
import csv,re

from .check import ROOT,OUT,read,restore,ident,integrity,connect,digest,save
from .count import compiler
from .star import same_ref
from alignmenttest.source import schema
from alignmenttest.keys import relations

def constant(p,unique):
    if not p.having:return False
    reject=not p.having[0](1,p.having[1])
    nonnull={(p.fact,f) for k,f in p.dimensions.values()}
    return reject and bool(unique & nonnull & set(p.groups))

def inspect(db,names,sql,p,failed):
    def answer():
        assert integrity(db)=="ok"
        return same_ref(db,names,sql,p)
    out=answer()
    extra=[]
    with restore(db):
        if p.fact in failed:
            assert p.fact=="wedding" and not out
            db.execute("""INSERT INTO wedding(Church_ID,Male_ID,Female_ID,Year)
            SELECT a.Church_ID,b.Male_ID,b.Female_ID,b.Year FROM wedding AS a JOIN wedding AS b
            ON a.Church_ID<>b.Church_ID WHERE NOT EXISTS
            (SELECT 1 FROM wedding AS w WHERE w.Church_ID=a.Church_ID AND w.Male_ID=b.Male_ID AND w.Female_ID=b.Female_ID)
            ORDER BY a.rowid,b.rowid LIMIT 1""")
            assert db.execute("SELECT changes()").fetchone()==(1,)
            alt=answer()
            assert out!=alt
            extra.append((p.fact,"add",sum(out.values()),sum(alt.values())))
            out=alt
        for t in sorted(failed-{p.fact}):
            k,={v[1]for v in p.projection if v and v[0]==t and v[1]!=p.dimensions[t][0]}
            db.execute(f"UPDATE {ident(t)} SET {ident(k)}=?",("Revised value",))
            alt=answer()
            assert out!=alt
            extra.append((t,"fill "+k,sum(out.values()),sum(alt.values())))
    assert {t for t,*_ in extra}==failed
    return extra

def load(label):
    with (OUT/(label+".csv")).open()as f:return list(csv.DictReader(f))

def main():
    for line in (ROOT/"nativejoins/followup.sha256").read_text().splitlines():
        d,path=line.split("  ")
        assert sha256((ROOT/path).read_bytes()).hexdigest()==d
    groups={(v["db"],v["sql"]):v for v in load("star-screen")if v["status"]=="ok"}
    archive,src=read()
    supplemental=[]
    programs={}
    with ZipFile(archive)as z:
        for name in sorted({k[0]for k in groups}):
            queries={digest(q):q for _,_,q in src[name]}
            with closing(connect(z.read(f"db-content/database/{name}/{name}.sqlite")))as db:
                names=schema(db)
                _,unique=relations(db,names)
                parse=compiler(db,names)
                for key,v in groups.items():
                    if key[0]!=name:continue
                    sql=queries[key[1]]
                    p=parse(sql)
                    ordered=int(bool(re.search(r"\border\s+by\b",sql,re.I)))
                    fixed=constant(p,unique)
                    programs[key]=(ordered,int(fixed),int(None in p.projection))
                    if fixed:
                        assert v["failed"]and not same_ref(db,names,sql,p)
                        supplemental.append(dict(db=name,sql=key[1],target="",edit="constant",before=0,after=0))
                    elif v["failed"]:
                        for t,action,a,b in inspect(db,names,sql,p,set(v["failed"].split())):
                            supplemental.append(dict(db=name,sql=key[1],target=t,edit=action,before=a,after=b))
    completed=[]
    for r in load("star-labels"):
        ordered,fixed,count=programs[r["db"],r["sql"]]
        if fixed:r.update(complete="",relaxed="",change="0")
        completed.append(dict(r,ordered=ordered,constant=fixed,count=count))
    assert programs.keys()==groups.keys()
    print("initially certified, constant, changes, ordered",Counter((x["certified"],x["constant"],x["change"],x["ordered"])for x in completed))
    save(OUT/"additional.csv",supplemental)
    save(OUT/"final.csv",completed)

if __name__=="__main__":main()
