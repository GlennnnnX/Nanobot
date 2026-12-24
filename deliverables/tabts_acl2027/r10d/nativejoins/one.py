"""Exhaust all single-key deletions for the original 21 strict programs. No model calls."""
from collections import defaultdict
from contextlib import closing
from zipfile import ZipFile
import csv
from .check import OUT,read,ident,restore,connect,digest,save,result,shuffled,changed
from alignmenttest.source import schema

def main():
    archive,groups=read()
    targets=defaultdict(dict)
    for v in csv.DictReader((OUT/"alternatives.csv").open()):
        if (v["reduced"],v["health"],v["declared"],v["decl_unique"],v["substitution"],v["limited"])!=("ok","ok","1","1","0","0"):continue
        targets[v["db"]][v["sql"],v["parent"],v["pk"]]=v
    assert sum(map(len,targets.values()))==21
    all_edits=[]
    with ZipFile(archive)as z:
        for name,entries in sorted(targets.items()):
            raw=z.read(f"db-content/database/{name}/{name}.sqlite")
            with closing(connect(raw))as db:
                db.execute("PRAGMA foreign_keys=OFF")
                names=schema(db)
                data={digest(q):q for _,_,q in groups[name]}
                for d,t,k in sorted(entries):
                    q=data[d]
                    old=result(db,names,q)
                    assert old["status"]=="ok"
                    ids=shuffled(db,name,t,k,9403)
                    for j in range(len(ids)+1):
                        with restore(db):
                            if j==len(ids):db.execute(f"DELETE FROM {ident(t)}")
                            else:
                                db.execute(f"DELETE FROM {ident(t)} WHERE rowid=?",(ids[j],))
                                assert db.execute("SELECT changes()").fetchone()==(1,)
                            v=result(db,names,q)
                            all_edits.append(dict(db=name,sql=d,parent=t,pk=k,n=len(ids),
                                         edit=j if j<len(ids)else"all",**changed(old,v)))
                    print(name,t,len(all_edits),flush=True)
    save(OUT/"single.csv",all_edits)

if __name__=="__main__":main()
