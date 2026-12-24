"""Small known-answer cases for the two independent interventions."""
from .calendar import *

def test():
    with closing(sqlite3.connect(":memory:",cached_statements=0))as db:
        db.executescript("""PRAGMA foreign_keys=OFF;
        CREATE TABLE d(k INTEGER PRIMARY KEY,label TEXT);
        CREATE TABLE f(i INTEGER PRIMARY KEY,did INTEGER REFERENCES d(k),day TEXT,x INTEGER);
        INSERT INTO d VALUES (1,'g'),(2,'h');
        INSERT INTO f VALUES(1,1,'2020-01-01',1),(2,1,'2020-02-01',2),
                        (3,NULL,'2021-01-01',3),(4,2,'2021-02-01',4);""")
        base=list(db.iterdump())
        names,inspect=inspector(db)
        q="SELECT sum(f.x) FROM f JOIN d ON f.did=d.k WHERE f.day<'2021-01-01'"
        z=Reads(db)
        v=result(z,names,q)
        assert z.fields=={('d','k'),('f','did'),('f','x'),('f','day')}
        assert v["status"]=="ok" and v["n"]==1
        h=digest(q)
        group={p:{h}for p in z.fields}
        effects=list(rotate(db,names,group,{h:(q,v)}))
        assert {r["field"]:r["kind"]for r in effects}==dict(k="key",day="day",did="key",x="format")
        assert [r["field"]for r in effects if r["changed"]]==["day"] and list(db.iterdump())==base
        _,options=inspect(q)
        (edge,alt),=[(e,s) for e,s in options if e["declared"]]
        assert not edge["substitution"]and alt
        attempts=list(partial(db,names,"toy",h,q,v,edge,alt))
        assert len(attempts)==2 and attempts[-1]["changed"] and list(db.iterdump())==base
        assert not inspect(q.replace("sum(f.x)","max(d.label)"))[1]
        assert stamp("year",2019)=="year"and stamp("x",2019)is None
        assert stamp("date","2023-02-29")is None and stamp("date","2024-02-29 13:00")=="day"
        # This query consumes a date but is independent of its association with an individual.
        x="SELECT count(*) FROM f WHERE day<'2021-01-01'"
        b=result(db,names,x)
        a,=rotate(db,names,{("f","day"):{1}},{1:(x,b)})
        assert a["same"] and list(db.iterdump())==base
        print("Calendar rotations, constant control, key protection, join removal and rollback passed.")
if __name__=="__main__":test()
