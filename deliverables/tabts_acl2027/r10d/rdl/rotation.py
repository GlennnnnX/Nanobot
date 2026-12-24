"""Permute payloads while preserving all column multisets and declared key entries."""
from collections import Counter
from pathlib import Path
import sys
import duckdb
from .source import source,uid,save
from .panel import query,compute,quote,normalize

def audit(con,db,tables):
    counts = {}
    rows = []
    for t,m in tables.items():
        cols = list(m["comments"])
        keys = m["primary_key"]
        for f in m["foreign_keys"]:
            parent,col=f["references"].split(".")
            assert col in tables[parent]["primary_key"]
        n,lo,hi = con.execute(f"SELECT count(*),min(rowid),max(rowid) FROM {quote(t)}").fetchone()
        assert n>1 and lo==0 and n==hi+1
        bad=0
        if keys:
            cond=" OR ".join(quote(c)+" IS NULL" for c in keys)
            labels=", ".join(map(quote,keys))
            bad=con.execute(f"SELECT count(*) FROM (SELECT {labels} FROM {quote(t)} GROUP BY {labels} HAVING count(*)>1 OR {cond})").fetchone()[0]
        indices=set(range(0,len(cols),2)) if not keys else {j for j,col in enumerate(cols) if col not in keys}
        assert 0<len(indices)<len(cols)
        rows.append(dict(db=db,table=t,n=n,nkeys=len(keys),badkey=bad,nfields=len(cols),moved=len(indices)))
        counts[t]=(n,", ".join(("b." if j in indices else "a.")+quote(c) for j,c in enumerate(cols)))
    return counts,rows

def compare(con,db,q,names,changed,counts,step):
    n,select=counts[changed]
    shift=1 if step=="one" else n//2
    first=None
    for order in ("ASC","DESC"):
        for t in sorted(names):
            src=quote(db)+".main."+quote(t)
            if t==changed:
                sql=f"SELECT {select} FROM {src} a JOIN {src} b ON b.rowid=(a.rowid+{shift})%{n} ORDER BY a.rowid {order}"
            else:sql=f"SELECT * FROM {src} ORDER BY rowid {order}"
            con.execute(f"CREATE OR REPLACE TEMP VIEW {quote(t)} AS "+sql)
        try:
            cur=con.execute(q)
            result=Counter()
            nrows=0
            while rows:=cur.fetchmany(512):
                nrows+=len(rows)
                if nrows>100000:return "size",None
                result.update(tuple(map(normalize,r)) for r in rows)
        except (duckdb.Error,ValueError,OverflowError,TypeError) as err:
            return type(err).__name__,None
        if first is None:first=result
        elif first!=result:return "unstable",None
    return "ok",first

def run(archive,folder,out):
    for db,tables,records,path in source(archive,folder):
        done=out/(db+"-rotate.csv")
        if done.exists():continue
        with duckdb.connect(str(path),read_only=True,config=dict(threads=1,enable_external_access=False,
                        autoinstall_known_extensions=False,autoload_known_extensions=False,
                        memory_limit="512MB")) as con:
            counts,tests=audit(con,db,tables)
            save(out/(db+"-keys.csv"),tests)
            records_out=[]
            for j,r in enumerate(records):
                q=r["evidence"]["golden_sql"]
                names,h,limit=query(con,q,tables)
                status,base=compute(con,db,q,names,"","")
                for t in sorted(names):
                    for cut in ("one","half"):
                        later="skip"
                        delta=joint=""
                        if status=="ok":
                            later,trial=compare(con,db,q,names,t,counts,cut)
                            if later=="ok":
                                delta=int(trial!=base)
                                joint=int(bool(base and trial))
                        records_out.append(dict(id=uid(db,r),db=db,sql=h,limited=limit,table=t,cut=cut,base=status,
                                                status=later,change=delta,both_nonempty=joint))
                if j%20==0:print(db,j+1,len(records_out),flush=True)
            save(done,records_out)
            print(db,len(records),len(records_out),Counter(v["status"] for v in records_out),flush=True)
if __name__=="__main__":run(*map(Path,sys.argv[1:]))
