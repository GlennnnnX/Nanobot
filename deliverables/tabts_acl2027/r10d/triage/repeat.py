"""Frozen selection messages for the two local readers. No rows or answers loaded."""
from hashlib import sha256
from zipfile import ZipFile
import json
from local4.packet import dumps, render, MODEL, WEIGHT
from switch import cards, instruction as doc, position
from . import instruction as core

ROOT=cards.BASE
WORK=ROOT/"work.nosync/readers"
OUT=ROOT/"results/readers"
MODELS={"qwen":(MODEL,WEIGHT,"grounding"),"phi":("Phi-4-mini-instruct-Q4_K_M",
        "01999f17c39cc3074afae5e9c539bc82d45f2dd7faa3917c66cbef76fce8c0c2","phi")}
BATCHES=("qwen50","phi50","phi46")

def prompt(model,msg):
    if model=="qwen":return render(msg)
    assert model=="phi" and [m["role"] for m in msg]==["system","user"]
    assert not any("<|" in m["content"] for m in msg)
    return "".join("<|"+r["role"]+"|>"+r["content"]+"<|end|>" for r in msg)+"<|assistant|>"

def pairs():
    with ZipFile(ROOT/"output/Classic400-v5.0-selection-local.zip")as z:
        schema=json.loads(z.read("schema.json"))
        guide=z.read("GUIDE.md").decode().rstrip()
        rules=json.loads(z.read("contract.json"))
        items={r["id"]:r for r in map(json.loads,z.read("requests.jsonl").splitlines())}
    assert len(items)==400
    for i,q in items.items():
        src=q["source"]
        payload=dict(task=core.TASK,source=src,schema=schema[src],contract=rules,guide=guide,prompt=q["prompt"])
        yield ["core50",i],core.SYSTEM,payload
    with ZipFile(ROOT/"output/TabTS-coverage-5.0-inputs-local.zip")as z:
        data={sha256(json.dumps(r,separators=(",",":")).encode()).hexdigest():r
              for r in map(json.loads,z.read("packets.jsonl").splitlines())}
    assert len(data)==1596
    for i,k,p in cards.packets():
        revised=items[i]["prompt"]
        expected=dict(p,prompt=revised,guide=guide)
        common=p["common_rules"]
        expected["common_rules"]=dict(common,notes=[*common["notes"],rules["notes"][10]])
        key=sha256(json.dumps(expected,separators=(",",":")).encode()).hexdigest()
        q=data.pop(key)
        assert q==expected and q["eligibility"]==cards.eligibility(q["source"],revised)
        yield ["doc50",i,k],doc.SYSTEM,q
    assert not data

def jobs(batch):
    data={}
    model=batch[:-2]
    def add(msg,route):
        text=prompt(model,msg)
        u=sha256(text.encode()).hexdigest()
        job=data.setdefault(u,dict(uid=u,messages=msg,positions=[]))
        assert job["messages"]==msg and route not in job["positions"]
        job["positions"].append(route)
    if batch.endswith("50"):
        for route,system,p in pairs():
            assert route[1] not in dumps(p)
            add([dict(role="system",content=system),dict(role="user",content=dumps(p))],route)
    if batch in ("qwen50","phi46"):
        for j in core.checked():
            for i in j["positions"]:add(j["messages"],["core46",i])
    if model=="phi":
        for j in doc.checked():
            for i,k in j["positions"]:
                if i=="probe" and batch=="phi50":add(j["messages"],["probe",k])
                if i!="probe" and batch=="phi46":add(j["messages"],["doc46",i,k])
    if batch=="phi50":
        for j in position.jobs():
            for key in j["positions"]:add(j["messages"],["position",*key])
    assert len(data)=={"qwen50":2396,"phi50":5392,"phi46":1996}[batch],len(data)
    return sorted(data.values(),key=lambda j:prompt(model,j["messages"]))

def checked(batch):
    for name in ("reading","replication"):
        for line in (ROOT/("triage/"+name+".sha256")).read_text().splitlines():
            digest,p=line.split("  ")
            assert sha256((ROOT/p).read_bytes()).hexdigest()==digest,p
    data=jobs(batch)
    assert core.manifest(data)==(ROOT/("triage/"+batch+".tsv")).read_text()
    return data

if __name__=="__main__":
    assert __debug__
    for batch in BATCHES:
        values=jobs(batch)
        print(batch,len(values),sum(len(v["positions"]) for v in values))
        with (ROOT/("triage/"+batch+".tsv")).open("x")as f:f.write(core.manifest(values))
