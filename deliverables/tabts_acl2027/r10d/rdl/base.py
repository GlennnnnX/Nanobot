"""Size and empty-output checks. Do not release row contents or score prose answers."""
from pathlib import Path
import sys
import duckdb
from .source import uid,source,save,read
from .panel import compute,query

def run(archive,folder,out):
    results=[]
    for db,tables,records,path in source(archive,folder):
        panel={r["id"]:r for r in read(out/(db+"-panel.csv"))}
        with duckdb.connect(str(path),read_only=True,config=dict(threads=1,enable_external_access=False,
                    autoinstall_known_extensions=False,autoload_known_extensions=False,memory_limit="512MB")) as con:
            for r in records:
                ident=uid(db,r)
                q=r["evidence"]["golden_sql"]
                names,h,limit=query(con,q,tables)
                status,base=compute(con,db,q,names,"","")
                assert panel[ident]["base"]==status and panel[ident]["sql"]==h
                raw=r["ground_truth"]["raw_value"]
                # Use only unambiguous published counts. Exclude scalar and flattened list conventions.
                expected=None
                if isinstance(raw,dict):expected=raw["total_count"]
                elif raw==[]:expected=0
                elif isinstance(raw,list) and isinstance(raw[0],list):expected=len(raw)
                n="" if base is None else sum(base.values())
                results.append(dict(id=ident,db=db,status=status,rows=n,
                             none="" if base is None else int(bool(base) and all(v is None for row in base for v in row)),
                             published_count="" if expected is None else expected,
                             match="" if expected is None or base is None else int(n==expected)))
    save(out/"base.csv",results)

if __name__=="__main__":run(*map(Path,sys.argv[1:]))
