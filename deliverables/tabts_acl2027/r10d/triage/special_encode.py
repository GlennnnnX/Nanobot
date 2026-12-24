"""CPU inference from a solver-only input ZIP. Do not import readers or labels."""
from hashlib import file_digest, sha256
from pathlib import Path
from unittest.mock import patch
import csv
import json
import socket
import sys
import torch
from transformers import AutoModel, AutoModelForCausalLM, AutoTokenizer
from .encode import describe, deny, read_inputs

TASK = "Given a request for an analytical report, retrieve database tables needed to compute its answer."
PREFIX = ('<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and the '
          'Instruct provided. Note that the answer can only be "yes" or "no".<|im_end|>\n<|im_start|>user\n')
SUFFIX = '<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n'
QUERY = "Represent this sentence for searching relevant passages: "

def inputs(path):
    tasks, schema = read_inputs(path)
    assert len(tasks) == 400
    def describe_table(t, definition):
        return (t+": "+", ".join(f.split()[0] for f in definition.split(", "))).replace("_"," ")
    docs = {(src,t):[f(t,v) for f in (describe_table,describe)]
            for src,tables in schema.items() for t,v in tables.items()}
    return tasks, docs, [(j,(r["source"],t)) for j,r in enumerate(tasks) for t in schema[r["source"]]]

def load_model(base, name):
    root = base/name
    manifest = "weights.sha256.txt" if name=="bge" else "special-weights.txt"
    files = [l.split() for l in Path(__file__).with_name(manifest).read_text().splitlines()]
    actual = set()
    for k,path,size,h in files:
        if k!=name: continue
        with (root/path).open("rb") as f:
            assert file_digest(f,"sha256").hexdigest()==h
        actual.add(path)
    assert {"config.json","tokenizer.json","model.safetensors","tokenizer_config.json"} <= actual
    local = dict(local_files_only=True,trust_remote_code=False)
    binary = name=="rerank"
    tokenizer = AutoTokenizer.from_pretrained(root,padding_side="left" if binary else "right",**local)
    loader = AutoModelForCausalLM if binary else AutoModel
    model = loader.from_pretrained(root,use_safetensors=True,dtype=torch.float32,**local).eval()
    if name=="schema":
        assert json.loads((root/"1_Pooling/config.json").read_bytes())["pooling_mode"]=="cls"
        assert json.loads((root/"config_sentence_transformers.json").read_bytes())["prompts"]["query"]==QUERY
    return tokenizer,model

def predict(base, name, tasks, docs, cases):
    tok, model = load_model(base,name)
    prompts = [t["prompt"] for t in tasks]
    binary = name=="rerank"
    if binary:
        yes,no = [tok.convert_tokens_to_ids(s) for s in ("yes","no")]
        assert all(tok.encode(k,add_special_tokens=False)==[n] for k,n in (("yes",yes),("no",no)))
        front,end = [tok.encode(k,add_special_tokens=False) for k in (PREFIX,SUFFIX)]
        text = [f"<Instruct>: {TASK}\n<Query>: {prompts[j]}\n<Document>: {docs[key][0]}" for j,key in cases]
        encoded = [front+ids+end for ids in tok(text,add_special_tokens=False)["input_ids"]]
    else:
        text = [QUERY+p for p in prompts]+[d for both in docs.values() for d in both]
        encoded = tok(text)["input_ids"]
    nmax = max(map(len,encoded))
    assert nmax <= (8192 if binary else 512)
    print(name,len(text),nmax,"tokens max",sum(map(len,encoded)),"in total",flush=True)
    data = [None]*len(text)
    order = sorted(range(len(text)),key=lambda j:len(encoded[j]))
    for pos in range(0,len(order),8):
        ids = order[pos:pos+8]
        x = tok.pad({"input_ids":[encoded[i] for i in ids]},padding=True,return_tensors="pt")
        assert x["attention_mask"].sum().item()==sum(len(encoded[i]) for i in ids)
        if binary:
            logits = model(**x,logits_to_keep=1,use_cache=False).logits[:, -1, :]
            values = logits[:,yes]-logits[:,no]
        else:
            values = torch.nn.functional.normalize(model(**x).last_hidden_state[:,0],p=2,dim=1)
        assert torch.isfinite(values).all()
        for i,v in zip(ids,values,strict=True):
            data[i] = v
        if pos%80==0: print(name,pos,flush=True)
    if binary:
        return [(v.item(),) for v in data]
    return [tuple(torch.dot(data[i],data[len(tasks)+2*list(docs).index(key)+k]).item() for k in (0,1))
            for i,key in cases]

def main(base,archive,dest,names):
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    tasks,docs,cases = inputs(archive)
    assert len(cases)==1732
    dest.mkdir(parents=True,exist_ok=True)
    for name in names:
        assert name in ("schema","bge","rerank")
        with torch.inference_mode(),patch.object(socket.socket,"connect",deny):
            scores = predict(base,name,tasks,docs,cases)
        with (dest/(name+".csv")).open("x") as f:
            w = csv.writer(f,lineterminator="\n")
            w.writerow(["id","source","table","hash","score"]+([] if name=="rerank" else ["spaces"]))
            for (j,(src,t)),values in zip(cases,scores,strict=True):
                digest = sha256(json.dumps([tasks[j]["prompt"],docs[src,t]]).encode()).hexdigest()
                w.writerow([tasks[j]["id"],src,t,digest,*values])
        print(name,"complete")

if __name__=="__main__":
    main(*map(Path,sys.argv[1:4]),sys.argv[4:])
