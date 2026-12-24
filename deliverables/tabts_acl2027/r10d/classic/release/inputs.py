"""Package the exact untouched solver payloads independently from the scorer."""
from zipfile import ZipFile
from pathlib import Path
import json

from distribution.package import OUT,package
from triage.repeat import pairs
from .wire import ticket,dumps

HERE=Path(__file__).resolve().parent
NAME="TabTS-inputs-5.0-local"

def build():
    files={"wire.py":(HERE/"wire.py").read_bytes(),"README.md":(HERE/"INPUTS.md").read_bytes()}
    data={"core":{},"policy":{}}
    systems={}
    for (key,i,*rest),system,p in pairs():
        task="core"if key=="core50"else "policy"
        s=ticket(p)
        assert i not in dumps(p) and s not in data[task] and systems.setdefault(task,system)==system
        data[task][s]=p
    for task,packets in data.items():
        assert len(packets)==(400 if task=="core"else 1596)
        files[task+".jsonl"]="".join(dumps(p)+"\n" for k,p in sorted(packets.items())).encode()
    files["system.json"]=json.dumps(systems,indent=2).encode()
    with ZipFile(OUT/"TabTS-coverage-5.0-inputs-local.zip")as z:
        assert set(z.read("packets.jsonl").splitlines())==set(files["policy.jsonl"].splitlines())
    package(NAME,files)

if __name__=="__main__":build()
