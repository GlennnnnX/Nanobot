"""Generate input-only variants for the same frozen bi-encoders."""
from hashlib import sha256
from zipfile import ZipFile
import json
from .build import ROOT,cells,GRID,RACE,parse
from .single import omit
from local4.packet import dumps

def variants():
    with ZipFile(ROOT/"output/Classic400-v5.0-selection-local.zip")as f:
        tasks={r["id"]:r for r in map(json.loads,f.read("requests.jsonl").splitlines())}
    for x,msg in cells():
        p=json.loads(msg[-1]["content"])
        src=p["source"]
        original=tasks[x["endpoint"]]
        q=original["prompt"]
        both=p["prompt"]
        glossary=both.endswith(GRID)and parse(original).field!="position gain"
        if glossary:assert src==RACE and "position gain"not in q
        forms=dict(original=q,single=omit(both),both=both,gloss=q+GRID if glossary else q)
        yield x,forms

def cases():
    rows={}
    for x,forms in variants():
        for k in ("single","both","gloss"):
            q=forms[k]
            if q==forms["original"]:continue
            u=sha256(q.encode()).hexdigest()
            row=dict(source=x["source"],id=u,prompt=q)
            assert rows.setdefault(u,row)==row
    return [rows[u]for u in sorted(rows)]

if __name__=="__main__":
    assert __debug__
    data=cases()
    target=ROOT/"work.nosync/triage/focus"
    target.mkdir(exist_ok=True)
    with ZipFile(ROOT/"output/Classic400-v5.0-selection-local.zip")as src,ZipFile(target/"inputs.zip","w")as f:
        f.writestr("schema.json",src.read("schema.json"))
        f.writestr("requests.jsonl","".join(dumps(r)+"\n"for r in data))
    print(len(data),"prompts to encode")
