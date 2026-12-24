"""Static positive and negative controls for the frozen dialect. No model output."""
from collections import Counter
import duckdb
from guard import guard,extract,OPTIONS,Unsupported
from classic.t4.score import ROOT,read
from classic.t3.contract import SCHEMA

DENY=["SELECT * FROM read_csv('test.csv')","FROM 'local.csv'","SELECT * FROM glob('*')",
      "SELECT getvariable('t')","SELECT current_setting('threads')",
      "SELECT current_user","SELECT current_date","SELECT * FROM duckdb_tables()",
      "SELECT * FROM information_schema.tables","SELECT * FROM sqlite_master",
      "SELECT * FROM pg_class","SELECT * FROM telemetry","SELECT * FROM v0_machines",
      "SELECT * FROM main.machines","SELECT * FROM 'abc.parquet'",
      "SELECT 2; SELECT 'more'","SELECT * FROM range(999999999)",
      "SELECT * FROM range(1,3+1)","SELECT * FROM query_table('machines')",
      "SELECT * FROM query('SELECT 2')","SELECT repeat('x',10000000)",
      "SELECT * FROM (SELECT * FROM telemetry)",
      "WITH x AS (SELECT * FROM machines) SELECT * FROM telemetry",
      "WITH RECURSIVE t AS (SELECT 1 a UNION ALL SELECT a+1 FROM t) SELECT * FROM t",
      "WITH x AS (SELECT * FROM telemetry) SELECT 1",
      "SELECT * FROM machines TABLESAMPLE 10%","EXPLAIN SELECT 1","INSTALL json",
      "LOAD json","SELECT 1; SET threads=2","SHOW TABLES","DROP TABLE machines",
      "EXPORT DATABASE 'n'","ATTACH 'test.db'","DETACH memory","SELECT $x",
      "COPY (SELECT 2) TO 'test.csv'","CALL pragma_version()","PRAGMA database_list",
      "SET enable_external_access=true","UPDATE machines SET machine_id=1","FROM machines SELECT rowid"]

def test():
    assert __debug__ and duckdb.__version__=="2.0.1"
    with duckdb.connect(config=OPTIONS)as db:
        db.execute("SET lock_configuration=true")
        for q in DENY:
            try:
                guard(db,q,["machines"])
            except (Unsupported,duckdb.Error):pass
            else:raise AssertionError(q)
        print(len(DENY),"rejected")
        for q in ("SELECT * FROM machines","WITH a AS (SELECT * FROM machines) SELECT * FROM a",
                  "FROM machines SELECT machine_id UNION ALL SELECT n FROM range(3) t(n)"):
            assert guard(db,q,["machines"])==["machines"]
        assert extract(dict(reply=dict(finish="stop"),final="```sql\nselect 1;\n```"))=="select 1;"
        request={r["id"]:r["source"]for r in read(ROOT/"requests.jsonl")}
        bad=Counter()
        for r in read(ROOT/"reference.jsonl"):
            try:
                assert guard(db,r["sql"],SCHEMA[request[r["id"]]])
            except (Unsupported,duckdb.Error)as e:bad[str(e)[:80]]+=1
        print(len(request),"full references checked",bad)
        assert not bad

if __name__=="__main__":test()
