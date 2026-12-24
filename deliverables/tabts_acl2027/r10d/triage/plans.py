from contextlib import closing
from zipfile import ZipFile
from tempfile import TemporaryDirectory
import duckdb,json
from pathlib import Path
from .design import ROOT
from .readers import save

def scans(items):
    for node in items:
        info=node["extra_info"]
        if "Table"in info:yield info["Table"].split(".")[-1].strip('"')
        yield from scans(node["children"])

def audit():
    assert duckdb.__version__=="2.0.1"
    with ZipFile(ROOT/"output/Classic400-v5.0-controller-local.zip")as z,TemporaryDirectory()as temp:
        schema=json.loads(z.read("schema.json"))
        full={r["id"]:r["sql"]for r in map(json.loads,z.read("reference.jsonl").splitlines())}
        reduced=list(map(json.loads,z.read("audit/reductions.jsonl").splitlines()))
        for src,tables in schema.items():
            with closing(duckdb.connect(config={"threads":1,"autoload_known_extensions":False,"autoinstall_known_extensions":False}))as db:
                p=Path(temp)/"source.csv"
                for t,definition in tables.items():
                    p.write_bytes(z.read(f"tables/{src}/{t}.csv"))
                    db.execute(f'CREATE TABLE "{t}" ({definition})')
                    db.execute(f'COPY "{t}" FROM ? (HEADER TRUE, DELIMITER \',\', NULL \'!!NULL!!\')',[str(p)])
                db.execute("SET enable_external_access=false")
                db.execute("SET lock_configuration=true")
                for r in reduced:
                    if r["source"]!=src:continue
                    for kind,query,target in (("full",full[r["id"]],"named"),("short",r["sql"],"kept")):
                        line,=db.execute("EXPLAIN (FORMAT JSON) "+query).fetchall()
                        assert line[0]=="physical_plan"
                        plan=set(scans(json.loads(line[1])))
                        assert plan<=set(r[target]),plan
                        yield dict(id=r["id"],source=src,program=kind,target=len(r["kept"]),written=len(r[target]),
                                   planned=len(plan),enough=int(plan>=set(r["kept"])),scans=" ".join(sorted(plan)))
def main():
    rows=list(audit())
    assert len(rows)==800
    from .labels import proposals
    for kind,n in (("full",1379),("short",1010)):
        group=[r for r in rows if r["program"]==kind]
        assert all(r["enough"]for r in group)
        assert sum(r["planned"]for r in group)==n
        assert sum(r["target"]<=3<r["planned"]for r in group)==(134 if kind=="full"else 0)
    for v in ("4.6","5.0"):
        selection=dict(proposals(v))
        for r in rows:
            if r["program"]=="full":
                t=set(r["scans"].split())
                assert len(t&selection[r["id"],"declared","3"])==len(t&selection[r["id"],"kept","3"])
    save(ROOT/"results/reading50/plans.csv",rows)
if __name__=="__main__":main()
