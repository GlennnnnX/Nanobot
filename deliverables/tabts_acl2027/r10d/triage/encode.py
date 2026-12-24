"""CPU-only, input-only feature extraction. Does not load the evaluator package."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import socket
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
import torch
import transformers
from transformers import AutoModel,AutoModelForSequenceClassification,AutoTokenizer
from .download import MODELS,FILES


def deny(*args,**kwargs):
    raise OSError("Network disabled for encoding")


def describe(t,columns):
    return (t+" "+ " ".join(part.split()[0]for part in columns.split(", "))).replace("_"," ")


def read_inputs(path):
    with ZipFile(path)as z:
        assert not any(k.endswith((".py","reference.jsonl"))or k.startswith("audit/")for k in z.namelist())
        tasks=list(map(json.loads,z.read("requests.jsonl").splitlines()))
        schema=json.loads(z.read("schema.json"))
        assert all(set(q)=={"source","id","prompt"}for q in tasks)
        return tasks,schema


def run(key,folder,inputs,output):
    checks=Path(__file__).with_name("weights.sha256.txt").read_text().splitlines()
    hashes={f:d for k,f,n,d in map(str.split,checks)if k==key}
    assert hashes.keys()==set(FILES)
    for f,d in hashes.items():
        assert sha256((folder/key/f).read_bytes()).hexdigest()==d
    tasks,schema=read_inputs(inputs)
    options=dict(local_files_only=True,trust_remote_code=False)
    tokenizer=AutoTokenizer.from_pretrained(folder/key,**options)
    loader=AutoModelForSequenceClassification if key=="cross"else AutoModel
    model=loader.from_pretrained(folder/key,use_safetensors=True,**options).eval()
    docs={(s,t):describe(t,v)for s,tables in schema.items()for t,v in tables.items()}
    cases=[(j,(q["source"],t))for j,q in enumerate(tasks)for t in schema[q["source"]]]
    prompts=[q["prompt"]for q in tasks]
    if key=="bge":
        prompts=["Represent this sentence for searching relevant passages: "+p for p in prompts]
    if key=="e5":
        prompts=["query: "+p for p in prompts]
        docs={t:"passage: "+d for t,d in docs.items()}
    if key=="cross":
        strings=[(prompts[j],docs[t])for j,t in cases]
    else:
        strings=prompts+list(docs.values())
    lengths=[len(tokenizer(*s,verbose=False)["input_ids"])if isinstance(s,tuple)
             else len(tokenizer(s,verbose=False)["input_ids"])for s in strings]
    print(key,len(strings),max(lengths),sum(x>512 for x in lengths),"too long",flush=True)
    order=sorted(range(len(strings)),key=lambda j:lengths[j])
    batches=[]
    with torch.inference_mode():
        for start in range(0,len(strings),8):
            batch=[strings[j]for j in order[start:start+8]]
            inp=tokenizer(batch,padding=True,truncation=True,max_length=512,return_tensors="pt")
            out=model(**inp)
            if key=="cross":
                value=out.logits.view(-1)
            else:
                hidden=out.last_hidden_state
                mask=inp.attention_mask.unsqueeze(-1)
                x=hidden[:,0]if key=="bge"else (hidden*mask).sum(1)/mask.sum(1)
                value=torch.nn.functional.normalize(x,p=2,dim=1)
            batches.append(value.cpu().numpy().copy())
            if start%200==0:print(key,start,flush=True)
    result=np.concatenate(batches)[np.argsort(order)]
    assert np.isfinite(result).all()
    info=dict(lengths=np.array(lengths),ids=np.array([q["id"]for q in tasks]),inputs=np.array([
        sha256(q["prompt"].encode()).hexdigest()for q in tasks]),tables=np.array([t[1]for j,t in cases]),
        position=np.array([j for j,t in cases]))
    if key=="cross":
        score=result
    else:
        index={t:j for j,t in enumerate(docs,len(prompts))}
        score=np.array([np.dot(result[j],result[index[t]])for j,t in cases])
        info["embeddings"]=result[:len(prompts)]
    np.savez_compressed(output/(key+".npz"),score=score,**info)
    print("Encoded",key,len(score),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("models",type=Path)
    p.add_argument("input",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--only",choices=list(MODELS))
    a=p.parse_args()
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    print(torch.__version__,transformers.__version__,np.__version__)
    a.output.mkdir(parents=True,exist_ok=True)
    with patch.object(socket.socket,"connect",deny),patch.object(socket,"getaddrinfo",deny):
        for k in [a.only]if a.only else MODELS:run(k,a.models,a.input,a.output)
