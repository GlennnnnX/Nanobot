"""One no-data table-selection message per distinct request. Scoring is a separate process."""
from argparse import ArgumentParser
import asyncio,json
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from local4 import archive,limited
from local4.packet import dumps,render

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
INPUT=ROOT/"output/Classic400-v4.6-selection-local.zip"
WORK=ROOT/"work.nosync/triage/instruction"
OUT=ROOT/"results/graded/instruction"
SYSTEM="Follow the task field. The prompt field describes the underlying computation. Return a JSON array of table names or null, with no explanation or markdown."
TASK=("Choose the smallest fixed set of whole relations sufficient to compute the requested "
      "answer across the evaluation databases, including any output labels. No database is "
      "shown. Return only a JSON array of distinct relation names, or null to abstain. "
      "An empty array proposes using zero tables. Do not compute the requested rows.")

def jobs():
    assert sha256(INPUT.read_bytes()).hexdigest()=="e87ddf9f9c9cfeb9e881e481e1b498acb286e9be6798d61da63448af7a67f0d7"
    with ZipFile(INPUT)as z:
        assert set(z.namelist())=={"GUIDE.md","schema.json","contract.json","requests.jsonl","README.md","SHA256SUMS"}
        schema=json.loads(z.read("schema.json"))
        contract=json.loads(z.read("contract.json"))
        guide=z.read("GUIDE.md").decode().rstrip()
        items=list(map(json.loads,z.read("requests.jsonl").splitlines()))
    by={}
    for q in items:
        src=q["source"]
        data=dict(task=TASK,source=src,schema=schema[src],contract=contract,guide=guide,prompt=q["prompt"])
        msg=[dict(role="system",content=SYSTEM),dict(role="user",content=dumps(data))]
        uid=sha256(render(msg).encode()).hexdigest()
        j=by.setdefault(uid,dict(uid=uid,messages=msg,positions=[]))
        assert j["messages"]==msg and q["id"]not in msg[1]["content"]
        j["positions"].append(q["id"])
    assert len(items)==len({q["id"]for q in items})==400
    return sorted(by.values(),key=lambda j:render(j["messages"]))

def manifest(data):
    return "".join(j["uid"]+"\t"+dumps(j["positions"])+"\n"for j in data)

def checked():
    data=jobs()
    assert manifest(data)==(HERE/"v46.tsv").read_text()
    return data

def sessions():
    with patch.multiple(archive,checked=checked,WORK=WORK,OUT=OUT,check=limited.check):
        yield from archive.sessions()

if __name__=="__main__":
    p=ArgumentParser()
    action=p.add_mutually_exclusive_group(required=True)
    action.add_argument("--freeze",action="store_true")
    action.add_argument("--models",type=Path)
    action.add_argument("--pack",action="store_true")
    action.add_argument("--nanobot",action="store_true")
    a=p.parse_args()
    if a.freeze:
        with (HERE/"v46.tsv").open("x")as f:f.write(manifest(jobs()))
        print(len(checked()),"requests")
    elif a.models:
        from local4 import collect
        with patch.object(collect,"checked",checked):
            asyncio.run(collect.run(a.models,False,WORK))
    else:
        with patch.multiple(archive,checked=checked,WORK=WORK,OUT=OUT,check=limited.check):
            if a.pack:archive.pack()
            else:asyncio.run(archive.replay())
