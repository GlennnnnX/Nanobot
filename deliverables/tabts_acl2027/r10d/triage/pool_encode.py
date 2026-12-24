"""New scores over the union of all table names. No label files in inference."""
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
import csv,json,socket,sys
import numpy as np
import torch
from transformers import AutoModelForSequenceClassification,AutoTokenizer
from . import encode
from .special_encode import load_model

@torch.inference_mode()
def links(weights,schema,directory):
    columns=[(t,c.split()[0]) for t,v in schema.items() for c in v.split(", ")]
    assert len(set(columns))==len(columns)==76
    docs=[" ".join(x).replace("_"," ") for x in columns]
    tok,model=load_model(weights,"bge")
    batch=tok(docs,return_tensors="pt",padding=True)
    assert batch.input_ids.shape[1]<512
    vectors=torch.nn.functional.normalize(model(**batch).last_hidden_state[:,0],p=2,dim=1)
    sims=vectors@vectors.T
    del model
    # The preceding query-table run verifies the entire cross-encoder checkpoint.
    files=Path(__file__).with_name("weights.sha256.txt").read_text().splitlines()
    named={f:d for k,f,n,d in map(str.split,files) if k=="cross"}
    assert set(named)==set(encode.FILES)
    for f,d in named.items():assert sha256((weights/"cross"/f).read_bytes()).hexdigest()==d
    local=dict(local_files_only=True,trust_remote_code=False)
    tok=AutoTokenizer.from_pretrained(weights/"cross",**local)
    model=AutoModelForSequenceClassification.from_pretrained(weights/"cross",use_safetensors=True,**local).eval()
    pairs=[(i,j) for i,t in enumerate(columns) for j,u in enumerate(columns) if i<j and t[0]!=u[0]]
    values=[]
    for j in range(0,len(pairs),16):
        texts=[(docs[i],docs[k]) for i,k in pairs[j:j+16]]
        batch=tok(texts,return_tensors="pt",padding=True)
        assert batch.input_ids.shape[1]<512
        values.extend(model(**batch).logits.view(-1).tolist())
    logits=dict(zip(pairs,values,strict=True))
    with (directory/"columns.csv").open("w") as f:
        out=csv.writer(f,lineterminator="\n")
        out.writerow(["i","j","cosine","logit"])
        for i in range(len(docs)):
            for j in range(i,len(docs)):
                out.writerow([i,j,sims[i,j].item(),logits.get((i,j),"")])

def run(weights,archive,directory):
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    tasks,schema=encode.read_inputs(archive)
    catalog={t:v for docs in schema.values() for t,v in docs.items()}
    assert len(tasks)==400 and len(catalog)==sum(map(len,schema.values()))==26
    directory.mkdir(parents=True,exist_ok=True)
    tmp=directory/"pooled.zip"
    with ZipFile(tmp,"w")as z:
        z.writestr("requests.jsonl","".join(json.dumps(dict(q,source="all"))+"\n" for q in tasks))
        z.writestr("schema.json",json.dumps({"all":catalog}))
    with patch.object(socket.socket,"connect",encode.deny),patch.object(socket,"getaddrinfo",encode.deny):
        for model in ("bge","e5","cross"):
            if not (directory/(model+".npz")).is_file():encode.run(model,weights,tmp,directory)
        links(weights,catalog,directory)
    cases=[(j,t) for j,r in enumerate(tasks) for t in catalog]
    scores=[]
    for k in ("bge","e5","cross"):
        with np.load(directory/(k+".npz"),allow_pickle=False)as z:
            assert list(z["ids"])==[r["id"] for r in tasks]
            assert list(z["inputs"])==[sha256(r["prompt"].encode()).hexdigest() for r in tasks]
            assert list(zip(z["position"],z["tables"]))==cases and max(z["lengths"])<=512
            scores.append(z["score"].astype(float))
    with (directory/"questions.csv").open("w")as f:
        out=csv.writer(f,lineterminator="\n")
        out.writerow(["id","table","bge","e5","cross"])
        for (j,t),values in zip(cases,zip(*scores),strict=True):out.writerow([tasks[j]["id"],t,*values])
    print(len(cases),"pairs",flush=True)

if __name__=="__main__":run(*map(Path,sys.argv[1:]))
