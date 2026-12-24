"""Only external query and catalog inputs are used here."""
from collections import defaultdict
from hashlib import sha256
import json,sys
from pathlib import Path
from zipfile import ZipFile
import numpy as np
from .design import FIXED,bm25,ROOT
from .readers import save

def build(stage,output="features.csv"):
    with ZipFile(stage/"queries.zip")as z:
        req=list(map(json.loads,z.read("requests.jsonl").splitlines()))
        schema=json.loads(z.read("schema.json"))
        flags=json.loads(z.read("flags.json"))
    scores={}
    index=[(j,t)for j,q in enumerate(req)for t in schema[q["source"]]]
    for k in FIXED[1:]:
        with np.load(stage/(k+".npz"),allow_pickle=False)as x:
            assert list(x["ids"])==[r["id"]for r in req] and list(x["inputs"])==[sha256(r["prompt"].encode()).hexdigest()for r in req]
            assert list(zip(x["position"],x["tables"]))==index and max(x["lengths"])<=512
            scores[k]=dict(zip(index,x["score"].astype(float),strict=True))
    queries=defaultdict(list)
    for j,r in enumerate(req):queries[r["source"]].append(j)
    rows=[]
    for s,catalog in schema.items():
        ids=queries[s]
        docs=[(t+" "+v.replace(", "," ")).replace("_"," ")for t,v in catalog.items()]
        lexical=bm25(docs,[req[j]["prompt"]for j in ids])
        for n,j in enumerate(ids):
            for i,t in enumerate(catalog):
                p,c,b=flags[s][t]
                rows.append(dict(db=s,id=req[j]["id"],table=t,parent=p,child=c,both=b,bm25=lexical[n,i],
                                  **{k:v[j,t]for k,v in scores.items()}))
    assert len(rows)==len(index)==1896
    path=ROOT/"results/cross_catalog"
    path.mkdir(parents=True,exist_ok=True)
    save(path/output,rows)

if __name__=="__main__":
    build(Path(sys.argv[1]),*sys.argv[2:])
