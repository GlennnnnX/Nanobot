"""Post hoc program checks for two cases in the calendar screen. Only aggregate results leave."""
from collections import Counter,defaultdict
from itertools import combinations
from math import isfinite
from .calendar import database,lists,restore,inspector,integrity,rotation,blocked,save,OUT
from relcheck.timed import stable

def value(db,names,sql):
    status,bags,_=stable(db,names,sql)
    assert status=="ok"and sum(bags.values())==1
    ((x,),)=bags
    assert type(x) in (int,float)and isfinite(x)
    return x

def check(db,t):
    assert db.execute("PRAGMA quick_check").fetchone()==("ok",)
    assert all(r[2].lower()==t for r in db.execute("PRAGMA foreign_key_check"))

def university(record):
    q=record["SQL"].strip().rstrip(";")
    assert record["db_id"]=="university"
    assert "United States of America"in record["evidence"]and "country"not in q.lower()
    extra=" INNER JOIN country AS d ON d.id=T3.country_id WHERE "
    with_country=q.replace(" WHERE ",extra)+" AND d.country_name='United States of America'"
    distinct=with_country.replace("COUNT(*)","COUNT(DISTINCT T2.university_id)")
    assert with_country!=distinct
    with database("train","university")as db:
        assert integrity(db)=="ok"
        names,inspect=inspector(db)
        (_,short),=[(v,s)for v,s in inspect(q)[1]if v["declared"]and s and v["parent"]=="university"]
        assert "university"not in stable(db,names,short)[2]
        def results():
            assert integrity(db)=="ok"
            r=tuple(value(db,names,p)for p in (q,with_country,distinct))
            assert r[0]==value(db,names,short)
            return r
        y=results()
        # Aggregate weights for each university. Keep the source's threshold and year.
        freq=Counter(x for x, in db.execute("""SELECT u.university_id FROM university_ranking_year u
          JOIN ranking_criteria r ON r.id=u.ranking_criteria_id
          WHERE r.criteria_name='Teaching' AND u.year=2011 AND u.score>90"""))
        (us,),=db.execute("SELECT id FROM country WHERE country_name='United States of America'")
        codes=dict(db.execute("SELECT id,country_id FROM university ORDER BY id"))
        assert set(freq)<=codes.keys()and y==(sum(freq.values()),sum(n for i,n in freq.items()if codes[i]==us),
                                                sum(codes[i]==us for i in freq))
        attempted=affected=unique=0
        swap=None
        for i,k in combinations(codes,2):
            if codes[i]==codes[k]:continue
            attempted+=1
            if (codes[i]==us)==(codes[k]==us):continue
            affected+=int(freq[i]!=freq[k])
            unique+=int(bool(freq[i])!=bool(freq[k]))
            if not swap and bool(freq[i])!=bool(freq[k]):swap=i,k
        a,b=swap
        with restore(db):
            db.executemany("UPDATE university SET country_id=? WHERE id=?",[(codes[b],a),(codes[a],b)])
            z=results()
            assert z[0]==y[0]and z[1]!=y[1]and z[2]!=y[2]
        with restore(db):
            db.execute("UPDATE country SET country_name='Altered' WHERE id=?",(us,))
            assert results()==(y[0],0,0)
        for statement in ("UPDATE ranking_criteria SET criteria_name='Altered' WHERE criteria_name='Teaching'",
                          "UPDATE university_ranking_year SET score=90 WHERE score>90"):
            with restore(db):
                db.execute(statement)
                assert results()==(0,0,0)
        with restore(db):
            db.execute("DELETE FROM university")
            check(db,"university")
            assert value(db,names,q)==0 and value(db,names,short)==y[0]
        assert results()==y and all(v>0 for v in y)
        return dict(reference=y[0],country_rows=y[1],country_distinct=y[2],
                    pairs=attempted,rows_changed=affected,distinct_changed=unique)

def growth(record):
    q=record["SQL"]
    assert record["db_id"]=="financial"
    with database("dev","financial")as db:
        assert integrity(db)=="ok"
        names,inspect=inspector(db)
        core={"loan","client","disp"}
        edges={(t,r[2])for t in core|{"account"}for r in db.execute("PRAGMA foreign_key_list("+t+")")}
        assert {(a,b)for a,b in edges if b in core|{"account"}}=={("loan","account"),("disp","client"),("disp","account")}
        reduced=[short for v,short in inspect(q)[1]if v["parent"]=="account"and v["substitution"]and short]
        assert len(reduced)==2
        def full():
            x=value(db,names,q)
            for short in reduced:
                assert "account"not in stable(db,names,short)[2]and value(db,names,short)==x
            return x
        y=full()
        # Assemble the contribution of each account without access to the account directory.
        clients=dict(db.execute("SELECT client_id,gender FROM client"))
        owners=defaultdict(list)
        for a,c,d,t in db.execute("SELECT account_id,client_id,disp_id,type FROM disp ORDER BY disp_id"):
            if a is not None and t=="OWNER"and clients.get(c)=="M":owners[a].append((c,d))
        sums=defaultdict(Counter)
        for a,t,x in db.execute("SELECT account_id,date,amount FROM loan"):
            assert type(x)is int
            if t[:4]in ("1996","1997")and a in owners:
                sums[a][t[:4]]+=x*len(owners[a])
        total=sum(sums.values(),Counter())
        def growth_rate(c):return float(c["1997"]-c["1996"])*100/c["1996"]
        assert total["1996"]>0 and growth_rate(total)==y
        with restore(db):
            unit,edits=rotation(db,"loan","date",blocked(db,names))
            assert unit=="day"and edits and integrity(db)=="ok"and round(full(),6)!=round(y,6)
        for stmt,j in (("UPDATE client SET gender='F' WHERE client_id=?",0),
                       ("UPDATE disp SET type='OTHER' WHERE disp_id=?",1)):
            for a in sorted(sums):
                with restore(db):
                    db.execute(stmt,(owners[a][0][j],))
                    assert integrity(db)=="ok"
                    if round(full(),6)!=round(y,6):break
            else:raise AssertionError(stmt)
        ids=[r[0]for r in db.execute("SELECT account_id FROM account ORDER BY account_id")]
        assert sums.keys()<=set(ids)
        n=0
        for a in ids:
            with restore(db):
                db.execute("DELETE FROM account WHERE account_id=?",(a,))
                # No other relationship can be violated by deleting a row in a trigger-free directory.
                x=value(db,names,q)
                assert x==growth_rate(total-sums.get(a,Counter()))
                if round(x,6)!=round(y,6):
                    if n==0:
                        check(db,"account")
                        assert all(value(db,names,r)==y for r in reduced)
                    n+=1
        assert n and full()==y and integrity(db)=="ok"
        return dict(accounts=len(ids),contributing=len(sums),growth_changed=n)

def run():
    cases=dict(lists())
    stats={**university(cases["train"][5007]),**growth(cases["dev"][169])}
    print(stats)
    save(OUT/"calendar-paired.csv",[stats])

if __name__=="__main__":
    assert __debug__
    run()
