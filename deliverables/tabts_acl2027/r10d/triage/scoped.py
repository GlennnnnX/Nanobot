"""Restrict the two global constraint maps, holding all source-local facts fixed."""
from argparse import ArgumentParser
from hashlib import sha256
from unittest.mock import patch
from . import local_read
from .repeat import ROOT, pairs, prompt, dumps, core

WORK=ROOT/"work.nosync/scoped"
OUT=ROOT/"results/scoped"

def scope(p):
    rules=p["contract"]
    allowed=set(p["schema"])
    for k,links in rules["foreign_keys"].items():
        assert all((k in allowed)==(parent in allowed)for _,parent,_ in links)
    clean=rules.copy()
    for name in ("keys","foreign_keys"):
        clean[name]={k:v for k,v in rules[name].items()if k in allowed}
        assert 0<len(clean[name])<len(rules[name])
    return dict(p,contract=clean)

def jobs(batch):
    model=batch[:-2]
    assert batch in ("qwen50","phi50")
    data=[]
    for t,s,p in pairs():
        if t[0]!="core50":continue
        m=[dict(role="system",content=s),dict(role="user",content=dumps(scope(p)))]
        uid=sha256(prompt(model,m).encode()).hexdigest()
        data.append(dict(uid=uid,messages=m,positions=[t]))
    assert len(data)==len({x["uid"]for x in data})==400
    return sorted(data,key=lambda x:prompt(model,x["messages"]))

def checked(batch):
    for f in ("scope","replication","reading"):
        for line in (ROOT/("triage/"+f+".sha256")).read_text().splitlines():
            h,k=line.split("  ",1)
            assert sha256((ROOT/k).read_bytes()).hexdigest()==h,k
    data=jobs(batch)
    assert core.manifest(data)==(ROOT/("triage/scoped-"+batch+".tsv")).read_text()
    return data

def sessions(batch):
    with patch.multiple(local_read,checked=checked,WORK=WORK,OUT=OUT):
        yield from local_read.sessions(batch)

if __name__=="__main__":
    assert __debug__
    p=ArgumentParser()
    p.add_argument("batch",choices=("qwen50","phi50"))
    p.add_argument("action",choices=("manifest","tokens","collect","pack"))
    args=p.parse_args()
    if args.action=="manifest":
        with (ROOT/("triage/scoped-"+args.batch+".tsv")).open("x")as handle:
            handle.write(core.manifest(jobs(args.batch)))
    else:
        with patch.multiple(local_read,checked=checked,WORK=WORK,OUT=OUT):
            local_read.run(args.batch,args.action)
