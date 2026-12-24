"""Tiny accepted and rejected examples. The caller must enforce the input contract."""
from collections import Counter
from contextlib import closing
from itertools import product
import sqlite3
from .count import Unsupported,compiler
from .star import same_ref
from .followup import constant
from alignmenttest.source import schema
from alignmenttest.keys import relations


def rejects(fn,code):
    try:fn()
    except Unsupported as e:
        assert str(e)==code,(str(e),code)
        return
    raise AssertionError(code)


def main():
    with closing(sqlite3.connect(":memory:",cached_statements=0))as db:
        db.executescript("""
        CREATE TABLE p(id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE q(id INTEGER PRIMARY KEY, title TEXT);
        CREATE TABLE f(id INTEGER PRIMARY KEY, x INTEGER REFERENCES p(id), y INTEGER REFERENCES q(id), z TEXT);
        CREATE TABLE a(id INTEGER PRIMARY KEY REFERENCES p(id));
        """)
        names=schema(db)
        parse=compiler(db,names)
        source=" FROM f JOIN p ON f.x=p.id"
        others=source+" JOIN q ON f.y=q.id"
        for sql,code in [
            ("SELECT f.id"+source+" LIMIT 1","clause"),
            ("SELECT f.id"+source+" WHERE f.x>0","clause"),
            ("SELECT p.id"+source.replace("JOIN","LEFT JOIN"),"join"),
            ("SELECT p.id"+source.replace("f.x","f.y"),"foreign-key"),
            ("SELECT COUNT(*),p.id"+source,"bare"),
            ("SELECT id"+source,"column"),
            ("SELECT *"+source,"expression"),
            ("SELECT f.id"+source+" GROUP BY f.id HAVING COUNT(p.name)>0","having")]:
            rejects(lambda:parse(sql),code)
        _,unique=relations(db,names)
        fixed=parse("SELECT a.id FROM a JOIN p ON a.id=p.id GROUP BY a.id HAVING COUNT(*)>1")
        assert constant(fixed,unique) and not constant(parse("SELECT f.x"+source+" GROUP BY f.x HAVING COUNT(*)>1"),unique)
        queries=[
            ("SELECT COUNT(*)"+source,{"f"}),("SELECT p.id"+source,{"f"}),
            ("SELECT DISTINCT p.id"+source,{"f"}),("SELECT p.name"+source,{"f","p"}),
            ("SELECT COUNT(*)"+source+" GROUP BY p.name",{"f","p"}),
            ("SELECT p.id,COUNT(*)"+source+" GROUP BY f.x HAVING COUNT(*)>1",{"f"}),
            ("SELECT f.id,p.id,q.title"+others,{"f","q"}),
            ("SELECT q.id,COUNT(*)"+others+" GROUP BY f.y",{"f"})]
        programs=[(sql,parse(sql),needed)for sql,needed in queries]
        tested=0
        for x,y,z in product((1,2,None),repeat=3):
            db.executescript("DELETE FROM f; DELETE FROM p; DELETE FROM q;")
            db.executemany("INSERT INTO f VALUES(?,?,?,?)",[(1,x,z,"A"),(2,y,2,"B")])
            db.executescript("INSERT INTO p VALUES(1,'A'),(2,'A'); INSERT INTO q VALUES(1,'B'),(2,'C');")
            for sql,p,needed in programs:
                assert p.label()==needed
                same_ref(db,names,sql,p)
                for t in p.dimensions:
                    assert p.label(t)==needed|{t}
                    db.execute("SAVEPOINT dropped")
                    db.execute("DELETE FROM "+t+" WHERE id=1")
                    same_ref(db,names,sql,p,t)
                    db.execute("ROLLBACK TO dropped")
                    db.execute("RELEASE dropped")
                    tested+=1
        db.executescript("UPDATE f SET x=1;")
        sql="SELECT f.z"+source+" GROUP BY f.x"
        rejects(lambda:same_ref(db,names,sql,parse(sql)),"ungrouped-display")
        db.execute("DELETE FROM p")
        sql="SELECT COUNT(*)"+source
        rejects(lambda:same_ref(db,names,sql,parse(sql)),"typed")
        assert same_ref(db,names,sql,parse(sql),"p")==Counter({(0,):1})
        print("Verified",tested,"temporary omissions plus grouping, invalid-contract and syntax checks.")

if __name__=="__main__":main()
