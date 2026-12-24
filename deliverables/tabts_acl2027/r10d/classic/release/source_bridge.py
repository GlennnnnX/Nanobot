"""Recompute all database integrity flags from the upstream releases."""
from contextlib import closing,contextmanager
from tempfile import TemporaryDirectory
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import csv,json,sqlite3
from upstream import questions,connect,integrity,save,HERE
from reductions import examine

BASE=Path(__file__).resolve().parent
OUT=BASE/"results/exportqa"
WORK=BASE/"scratch"
HISTORY=BASE/"results/relcheck/timed-inventory.csv"

def sources():
    allq=questions()
    for dbname,q in sorted(allq.items()):
        bird=q[0][0]!="spider"
        archive=HERE/("bird/minidev.zip" if bird else "qt/db-content.zip")
        root="minidev/MINIDEV/dev_databases" if bird else "db-content/database"
        with ZipFile(archive)as z:
            raw=z.read(f"{root}/{dbname}/{dbname}.sqlite")
        yield dbname,q,raw

@contextmanager
def inspect_db(bird,raw):
    if not bird:
        with closing(connect(raw))as db:yield db
        return
    with TemporaryDirectory(dir=WORK)as d:
        path=Path(d)/"copy.sqlite"
        path.write_bytes(raw)
        uri=path.absolute().as_uri()+"?immutable=1&mode=ro"
        with closing(sqlite3.connect(uri,uri=True,cached_statements=0))as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED,0)
            yield db

def prepare():
    assert __debug__ and sqlite3.sqlite_version=="3.53.1"
    WORK.mkdir()
    HISTORY.parent.mkdir(parents=True)
    OUT.mkdir(parents=True)
    items=[]
    hashes={}
    alternatives=[]
    for name,rows,raw in sources():
        with inspect_db(rows[0][0]!='spider',raw)as db:
            flag=integrity(db)
            for source in sorted({x[0] for x in rows}):
                queries=[(i,sql,{}) for s,i,_,sql,_ in rows if s==source]
                for r,variants in examine(db,source,name,queries):
                    assert r["integrity"]==flag
                    items.append(r)
                    alternatives.extend(variants)
        print(name,flag,len(rows),flush=True)
        if flag=="ok":hashes[name]=sha256(raw).hexdigest()
    assert len(hashes)==23 and len(items)==1891
    save(HISTORY,items)
    save(HISTORY.with_name("timed-alternatives.csv"),alternatives)
    (WORK/"digests.json").write_text(json.dumps(hashes,sort_keys=True))

def archive():
    hashes=json.loads((WORK/"digests.json").read_text())
    for name,rows,raw in sources():
        if name not in hashes:continue
        assert hashes.pop(name)==sha256(raw).hexdigest()
        yield name,raw
    assert not hashes

def checked(name="plan"):
    for h,path in (s.split("  ") for s in (BASE/"SHA256SUMS").read_text().splitlines()):
        assert sha256((BASE/path).read_bytes()).hexdigest()==h,path

if __name__=="__main__":
    checked()
    prepare()
