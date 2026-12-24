"""Post hoc review of the two unanimous disagreements. Do not change any labels."""
from collections import Counter
from contextlib import closing
from itertools import combinations
from zipfile import ZipFile
import re
from .check import OUT,read,restore,connect,digest,save,integrity
from .followup import load
from .star import empty,rotate
from .count import compiler
from alignmenttest.source import schema
from relcheck.timed import stable


def main():
    bad={int(r["id"]):r for r in load("review")if r["none_correct"]=="1"}
    assert set(bad)=={1390,1621}
    assert bad[1390]["constant"]=="1" and set(bad[1390]["omit"].split())=={"student","advisor"}
    assert bad[1621]["omit"]=="orders"
    archive,groups=read()
    name=bad[1621]["db"]
    q,=[q for i,t,q in groups[name]if i==1621]
    assert digest(q)==bad[1621]["sql"]
    alt,n=re.subn(r"(?i)count\(\*\)","COUNT(DISTINCT T3.customer_id)",q)
    assert n==1
    with ZipFile(archive)as z,closing(connect(z.read(f"db-content/database/{name}/{name}.sqlite")))as db:
        db.execute("PRAGMA foreign_keys=OFF")
        names=schema(db)
        def answer(sql):
            assert integrity(db)=="ok"
            status,out,tables=stable(db,names,sql)
            assert status=="ok"and tables=={"order_items","products","orders"}
            return out
        lines,buyers=answer(q),answer(alt)
        assert sum(lines.values())==sum(buyers.values())==10 and sum((lines-buyers).values())==1
        assert {(x,n,m)for x,n in lines for y,m in buyers if x==y and n!=m}=={(x,4,3)for x,n in lines if n==4}
        # The same fact and name sources remain necessary for the alternative report.
        p=compiler(db,names)(q)
        with restore(db):
            empty(db,names,p)
            assert answer(alt)==buyers
            db.execute("DELETE FROM order_items")
            assert not answer(alt)
        with restore(db):
            rotate(db,name,"products","product_id")
            assert answer(alt)!=buyers
        def rows():return list(db.execute("SELECT order_id,customer_id FROM orders ORDER BY order_id"))
        frozen=rows()
        histogram=Counter(b for _,b in frozen)
        assert None not in histogram
        out=[]
        for j,((a,x),(b,y))in enumerate(combinations(frozen,2)):
            with restore(db):
                db.executemany("UPDATE orders SET customer_id=? WHERE order_id=?",[(x,b),(y,a)])
                assert Counter(v for _,v in rows())==histogram
                assert answer(q)==lines
                new=answer(alt)
                out.append(dict(id=1621,swap=j,distinct=int(x!=y),line_change=0,
                    buyer_change=int(new!=buyers),changed_groups=sum((new-buyers).values())))
        assert rows()==frozen and answer(alt)==buyers
        assert (len(out),sum(r["distinct"]for r in out),sum(r["buyer_change"]for r in out))==(105,101,8)
        save(OUT/"interpretations.csv",out)
        print("Row 1390 is constant. Row 1621 has 8 buyer-count changes in 101 nontrivial swaps, zero line-count changes.")

if __name__=="__main__":main()
