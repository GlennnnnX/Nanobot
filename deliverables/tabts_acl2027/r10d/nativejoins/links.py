"""Reconstruct external mention indicators with the upstream files present locally."""
from collections import defaultdict
from hashlib import file_digest, sha256
from pathlib import Path
from zipfile import ZipFile
import csv
import json
import sys

HASHES = {
    "grounding/lever.zip":"6ac87f614a49b2c5d295f74459b100491a6d59c98dc6d44e7a02a042a4fd8ae7",
    "linkage/spider_ant_train.json":"16f7791d4db9ee6dd8797f0e5d5f299bee18fe94b26d9bf102d96740094ef8a5",
    "nativejoins/train.parquet":"cb4b681558f6f8f428e516fb94c5a1cb19c5a0a0c153c0618c8cc4a28115d4cb"}

def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))

def save(path,rows):
    with path.open("w") as f:
        writer = csv.DictWriter(f,fieldnames=rows[0],lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

def align(source,catalog):
    import duckdb
    for p,h in HASHES.items():
        with (source/p).open("rb") as f:
            assert file_digest(f,"sha256").hexdigest()==h,p
    with duckdb.connect(config=dict(threads=1,autoinstall_known_extensions=False,autoload_known_extensions=False)) as db:
        original = db.execute("SELECT db_id,question,query,question_toks FROM read_parquet(?,file_row_number=true) ORDER BY file_row_number",
                              [str(source/"nativejoins/train.parquet")]).fetchall()
    ant = json.loads((source/"linkage/spider_ant_train.json").read_bytes())
    assert len(original)==len(ant)==7000
    metadata = {}
    with ZipFile(source/"grounding/lever.zip") as z,z.open("spider/spider_codex_verification_train.jsonl") as f:
        for line in f:
            v = json.loads(line)["metadata"]
            key = v["db_id"],v["question"],v["query"]
            val = v["db_table_headers"], v["sql"]["from"]["table_units"]
            if key in metadata:
                assert metadata[key]==val
            metadata[key] = val
    for r in catalog:
        i = int(r["id"])
        db,q,sql,tokens = original[i]
        assert (db,sha256(q.encode()).hexdigest(),sha256(sql.encode()).hexdigest())==(r["db"],r["prompt"],r["sql"])
        name = db,q,sql
        out = dict(id=i,db=db,sql=r["sql"],source_match=int(name in metadata),parsed=0,invalid=0,
                   token_match=int(len(tokens)==len(ant[i])),wildcard=0,tbl="",col="",val="",linked="")
        if name in metadata:
            hdr,units = metadata[name]
            tables = [t.lower() for t in hdr]
            cols = [None]+[t.lower() for t in hdr for _ in hdr[t]]
            names = {tables[j] for tag,j in units if tag=="table_unit"}
            out["parsed"] = int(names==set(r["named"].split()) and len(units)==len(names))
            links = {k:set() for k in ("tbl","col","val")}
            for tag in ant[i]:
                if not tag: continue
                k,j = tag["type"],tag["id"]
                arr = tables if k=="tbl" else cols
                if k not in links or type(j)!=int or j not in range(len(arr)):
                    out["invalid"]+=1
                elif arr[j] is None:
                    out["wildcard"]+=1
                else:
                    links[k].add(arr[j])
            for k,v in links.items(): out[k] = " ".join(sorted(v))
            out["linked"] = " ".join(sorted(set.union(*links.values())))
        yield out

if __name__=="__main__":
    where,cats,dest = map(Path,sys.argv[1:])
    rows = list(align(where,read(cats)))
    assert len(rows)==324
    print(len(rows),{k:sum(r[k] for r in rows) for k in ("source_match","parsed","invalid","token_match","wildcard")})
    dest.mkdir(parents=True,exist_ok=True)
    save(dest/"mentions.csv",rows)
