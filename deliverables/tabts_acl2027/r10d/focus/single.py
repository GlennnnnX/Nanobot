"""Matched deletion of the stale clause. Reuse the frozen inference procedure."""
from argparse import ArgumentParser
from hashlib import sha256
from unittest.mock import patch
import json
from local4.packet import dumps
from triage.repeat import prompt
from triage import local_read
from .build import cells,manifest,resolve,ROOT,HERE
from .score import key

WORK=ROOT/"work.nosync/single"
OUT=ROOT/"results/single"

def omit(sentence):
    a,b,remainder=sentence.split(". ",2)
    old=[k for k,v in enumerate((a,b))if v.startswith("The earlier report ")]
    assert len(old)==1
    return (b if old[0]==0 else a)+". "+remainder

def jobs(model):
    by={}
    for meta,msg in cells():
        p=json.loads(msg[1]["content"])
        q=p["prompt"]
        p["prompt"]=omit(q)
        x,y,body=q.split(". ",2)
        earlier=(x,y)[1-meta["order"]]
        assert earlier.startswith("The earlier report ")
        assert resolve(p["source"],earlier+". "+p["prompt"])==resolve(p["source"],q)
        assert p["prompt"].endswith(body)
        msg=[msg[0],dict(role="user",content=dumps(p))]
        uid=sha256(prompt(model,msg).encode()).hexdigest()
        j=by.setdefault(uid,dict(uid=uid,messages=msg,positions=[]))
        assert j["messages"]==msg
        j["positions"].append(meta)
    positions=set()
    for j in by.values():
        at={key(x)for x in j["positions"]}
        assert not positions&at and len(at)==len(j["positions"])
        assert all((p,c,1-o,k)in at for p,c,o,k in at)
        positions|=at
    assert len(positions)==360
    return sorted(by.values(),key=lambda j:prompt(model,j["messages"]))

def checked(batch):
    for f in (HERE/"frozen.sha256",HERE/"single.sha256"):
        for line in f.read_text().splitlines():
            h,path=line.split("  ")
            assert sha256((ROOT/path).read_bytes()).hexdigest()==h,path
    model=batch[:-2]
    data=jobs(model)
    assert manifest(data)==(HERE/("single-"+model+".tsv")).read_text()
    return data

def sessions(model):
    with patch.multiple(local_read,checked=checked,WORK=WORK,OUT=OUT):
        yield from local_read.sessions(model+"50")

if __name__=="__main__":
    assert __debug__
    p=ArgumentParser()
    p.add_argument("model",choices=("phi","qwen"))
    p.add_argument("action",choices=("manifest","collect","pack","replay"))
    args=p.parse_args()
    if args.action=="manifest":
        data=jobs(args.model)
        with (HERE/("single-"+args.model+".tsv")).open("x")as f:f.write(manifest(data))
        print(args.model,len(data))
    else:
        with patch.multiple(local_read,checked=checked,WORK=WORK,OUT=OUT):
            local_read.run(args.model+"50",args.action)
