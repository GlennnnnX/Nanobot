"""Fixed RDL-Bench release. Never run any software from inside the archive."""
from hashlib import file_digest, sha256
from pathlib import Path
from zipfile import ZipFile
import csv
import json
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT/"work.nosync/rdl"
OUT = ROOT/"results/rdl"
DOMAINS = {"olist":103,"airline":183,"stats":118}
DIGEST = "25e048c6da8b04997b93a9cd16f0e7431b5289caf44dcd998e133e6f1a6f97cd"
PREFIX = "rdl-bench-v2.0/"

def read(p):
    with p.open() as f: return list(csv.DictReader(f))

def save(p,rows):
    with p.open("w") as f:
        w = csv.DictWriter(f,rows[0],lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

def source(archive,folder):
    with archive.open("rb") as f: assert file_digest(f,"sha256").hexdigest()==DIGEST
    folder.mkdir(exist_ok=True,parents=True)
    with ZipFile(archive) as z:
        def load(name): return json.loads(z.read(PREFIX+name))
        metadata = load("manifest.json")
        assert metadata["version"]=="2.0"
        for db,count in DOMAINS.items():
            d=metadata["domains"][db]
            ids=set(load(d["splits"])["test"])
            all_rows=load(d["instances"])
            examples=[r for r in all_rows if r["instance_id"] in ids and r["metadata"]["query_type"]!="Predictive"]
            assert len(examples)==len({r["instance_id"] for r in examples})==count
            tables=load(d["metadata"])["tables"]
            path=folder/(db+".duckdb")
            with z.open(PREFIX+d["database"]) as src:
                if path.exists():
                    with path.open("rb") as f: assert file_digest(f,"sha256").hexdigest()==file_digest(src,"sha256").hexdigest()
                else:
                    with path.open("xb") as f: shutil.copyfileobj(src,f)
            yield db,tables,examples,path

def prompts(r):
    q=r["question"]
    assert len(q["nl_variants"])==3
    return [q["primary_nl"],*q["nl_variants"]]

def uid(db,r):
    return db+"-"+r["instance_id"]

def inventory(archive,folder):
    import duckdb
    packets=[]
    catalogs={}
    descriptions={}
    for db,tables,records,path in source(archive,folder):
        tables_by_name=catalogs[db]={}
        descriptions[db]={}
        with duckdb.connect(str(path),read_only=True,config=dict(threads=1,enable_external_access=False,
                autoload_known_extensions=False,autoinstall_known_extensions=False)) as con:
            assert {x[0].lower() for x in con.execute("show tables").fetchall()}==tables.keys()
            for t,m in tables.items():
                cols = [x[0].lower() for x in con.execute('describe "' + t + '"').fetchall()]
                assert [v.lower() for v in m["comments"]]==cols and all(" " not in c for c in cols)
                tables_by_name[t]=", ".join(cols)
                descriptions[db][t]=m["description"]
        for r in records:
            for j,q in enumerate(prompts(r)):
                packets.append(dict(source=db,id=uid(db,r)+f"/{j}",prompt=q))
    assert len({p["id"] for p in packets})==1616
    dest=folder/"queries.zip"
    with ZipFile(dest,"w") as z:
        z.writestr("requests.jsonl","".join(json.dumps(p)+"\n" for p in packets))
        z.writestr("schema.json",json.dumps(catalogs))
        z.writestr("descriptions.json",json.dumps(descriptions))
    print("Input-only packets",len(packets),"queries, pairs",sum(len(catalogs[p["source"]]) for p in packets))
if __name__=="__main__":inventory(*map(Path,sys.argv[1:]))
