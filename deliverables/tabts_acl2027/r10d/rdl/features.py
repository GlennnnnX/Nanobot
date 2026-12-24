"""Assemble row-free scores. The only archive accessible to this stage is the input ZIP."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np
from triage.design import FIXED,bm25
from .source import save

def build(folder,out):
    with ZipFile(folder/"queries.zip") as z:
        req=list(map(json.loads,z.read("requests.jsonl").splitlines()))
        schema=json.loads(z.read("schema.json"))
        desc=json.loads(z.read("descriptions.json"))
    pairs=[(j,t) for j,r in enumerate(req) for t in schema[r["source"]]]
    assert len(req)==1616 and len(pairs)==21392
    rows=[dict(db=req[j]["source"],id=req[j]["id"],table=t) for j,t in pairs]
    for style in ("names","context"):
        lexical={}
        for s,catalog in schema.items():
            pos=[j for j,r in enumerate(req) if r["source"]==s]
            docs=[(t+" "+v.replace(", "," ")).replace("_"," ")+(" "+desc[s][t] if style=="context" else "")
                  for t,v in catalog.items()]
            values=bm25(docs,[req[j]["prompt"] for j in pos])
            for j,x in zip(pos,values,strict=True):
                for t,v in zip(catalog,x,strict=True):lexical[j,t]=v
        for pair,r in zip(pairs,rows):r[style+"_bm25"]=lexical[pair]
        for k in FIXED[1:]:
            if k=="cross" and style=="context":continue
            with np.load(folder/style/(k+".npz"),allow_pickle=False) as x:
                assert list(x["ids"])==[r["id"] for r in req]
                assert list(x["inputs"])==[sha256(r["prompt"].encode()).hexdigest() for r in req]
                assert list(zip(x["position"],x["tables"]))==pairs and np.isfinite(x["score"]).all()
                print(style,k,"length max",max(x["lengths"]),"truncated",sum(x["lengths"]>512))
                for r,v in zip(rows,x["score"].astype(float),strict=True):r[style+"_"+k]=v
    save(out/"features.csv",rows)

if __name__=="__main__":build(*map(Path,sys.argv[1:]))
