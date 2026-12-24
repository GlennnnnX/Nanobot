"""Isolated read-only deletion comparisons. No result values enter the CSVs."""
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import math
import re
import sys

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope
from .source import source,uid,save

FORMS=set("""Alias And Avg Between Boolean CTE Case Coalesce Column Count DayOfWeek Distinct EQ Except Exists
Extract From GT GTE Group Having Identifier If In Intersect Is Join LT LTE Length Like Limit Literal
Max Min Mul NEQ Neg Not Null Order Ordered Paren Select Star Subquery Sum Table TableAlias Var Where With""".split())
CUTS = ("empty", "0","1","2","3","4")

def quote(t):
    assert re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",t)
    return '"'+t+'"'

def query(con,q,tables):
    statement, = con.extract_statements(q)
    assert str(statement.type)=="StatementType.SELECT"
    node, = sqlglot.parse(q,read="duckdb")
    assert {type(x).__name__ for x in node.walk()} <= FORMS
    assert all(not x.db and not x.catalog and isinstance(x.this,exp.Identifier) for x in node.find_all(exp.Table))
    names = {v.name.lower() for s in traverse_scope(node) for _,v in s.selected_sources.values() if isinstance(v,exp.Table)}
    assert names and names<=tables.keys()
    assert all(x.name.lower()!="rowid" for x in node.find_all(exp.Column))
    return names,sha256(node.sql("duckdb").encode()).hexdigest(),int(bool(node.find(exp.Limit)))

def links(con,db,tables):
    missing = defaultdict(set)
    unknown = set()
    records = []
    for t,m in tables.items():
        for f in m["foreign_keys"]:
            c = f["column"]
            parent,a = f["references"].split(".")
            assert c in m["comments"] and a in tables[parent]["comments"]
            # Each child with matches loses all of them if all matching rowids
            # are in the same deleted bucket. A deleted child cannot lose a match.
            sql = f"""SELECT count(*) FILTER(WHERE n=0), count(*) FILTER(WHERE n>0),
                        {', '.join(f'count(*) FILTER(WHERE lo={j} and hi={j}' +
                        (f' and i%5!={j}' if t==parent else '')+')' for j in range(5))}
                      FROM (SELECT c.rowid i,count(p.rowid) n,min(p.rowid%5) lo,max(p.rowid%5) hi
                          FROM {quote(t)} c LEFT JOIN {quote(parent)} p ON c.{quote(c)}=p.{quote(a)}
                          WHERE c.{quote(c)} IS NOT NULL GROUP BY c.rowid)"""
            try:
                pre,linked,*new = con.execute(sql).fetchone()
                if linked and t!=parent:missing[parent].add("empty")
                missing[parent].update(str(j) for j,v in enumerate(new) if v)
            except duckdb.Error:
                unknown.add(parent)
                pre,linked = "", ""
                new = [""]*5
            records.append(dict(db=db,child=t,field=c,parent=parent,key=a,pre=pre,linked=linked,
                                **{f"new{j}":v for j,v in enumerate(new)}))
    return records,missing,unknown

def normalize(v):
    if type(v) in (float,Decimal):
        if not math.isfinite(v): raise ValueError()
        return round(Decimal(str(v)),6)
    return v

def compute(con,db,q,names,changed,cut):
    first=None
    for order in ("ASC","DESC"):
        for t in sorted(names):
            clause = ""
            if t==changed:
                clause = "WHERE false" if cut=="empty" else "WHERE rowid%5!="+cut
            con.execute(f"CREATE OR REPLACE TEMP VIEW {quote(t)} AS SELECT * FROM {quote(db)}.main.{quote(t)} {clause} ORDER BY rowid {order}")
        try:
            cur=con.execute(q)
            result=Counter()
            n=0
            while rows:=cur.fetchmany(512):
                n+=len(rows)
                if n>100000:return "size",None
                result.update(tuple(map(normalize,r)) for r in rows)
        except (duckdb.Error,ValueError,OverflowError,TypeError) as err:
            return type(err).__name__,None
        if first is None: first=result
        elif first!=result:return "unstable",None
    return "ok",first

def run(archive,folder,out):
    assert duckdb.__version__=="2.0.1" and sqlglot.__version__=="30.41.0"
    out.mkdir(exist_ok=True,parents=True)
    for db,tables,records,path in source(archive,folder):
        done=out/(db+"-panel.csv")
        if done.exists():continue
        with duckdb.connect(str(path),read_only=True,config=dict(threads=1,enable_external_access=False,
                        autoinstall_known_extensions=False,autoload_known_extensions=False,
                        memory_limit="512MB")) as con:
            assert con.execute("select current_database()").fetchone()[0]==db
            assert not con.execute("SELECT 1 FROM duckdb_constraints()").fetchall()
            edges,loss,unknown = links(con,db,tables)
            save(out/(db+"-edges.csv"),edges)
            print(db,"associations",len(edges),"unknown",sorted(unknown),flush=True)
            rows=[]
            for j,r in enumerate(records):
                q=r["evidence"]["golden_sql"]
                names,h,limit=query(con,q,tables)
                m=r["metadata"]
                assert names=={v.lower() for v in m["complexity"]["tables_involved"]}
                common=dict(id=uid(db,r),db=db,sql=h,kind=m["query_type"],limited=limit,named=" ".join(sorted(names)))
                status,base=compute(con,db,q,names,"","")
                for t in sorted(names):
                    for cut in CUTS:
                        later="skip"
                        delta=joint=""
                        if status=="ok":
                            later,trial=compute(con,db,q,names,t,cut)
                            if later=="ok":
                                delta=int(trial!=base)
                                joint=int(bool(trial and base))
                        rows.append(dict(**common,table=t,cut=cut,base=status,status=later,change=delta,
                                         both_nonempty=joint,new_orphan=int(cut in loss[t]),unknown=int(t in unknown)))
                if j%10==0: print(db,j+1,len(rows),flush=True)
            save(done,rows)
            print(db,len(records),len(rows),Counter(x["status"] for x in rows),flush=True)
if __name__=="__main__":run(*map(Path,sys.argv[1:]))
