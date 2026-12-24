"""One independent Nanobot episode per unique solver input. Freeze before collection."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
import asyncio
from local4 import archive,limited
from local4.packet import dumps,render
from .cards import BASE,packets,probes

HERE=BASE/"switch"
WORK=BASE/"work.nosync/switch/instruction"
OUT=BASE/"results/switch/instruction"
SYSTEM=("Follow the task field. The prompt field, if present, describes the underlying computation. "
        "Return only a JSON array of table names or null, with no explanation or markdown.")

def jobs():
    by={}
    def add(p,route):
        msg=[dict(role="system",content=SYSTEM),dict(role="user",content=dumps(p))]
        u=sha256(render(msg).encode()).hexdigest()
        j=by.setdefault(u,dict(uid=u,messages=msg,positions=[]))
        assert j["messages"]==msg and route not in j["positions"]
        j["positions"].append(route)
    for i,k,p in packets():
        assert i not in dumps(p)
        add(p,[i,k])
    for j,p in enumerate(probes()):add(p,["probe",j])
    return sorted(by.values(),key=lambda j:render(j["messages"]))

def manifest(data):
    return "".join(j["uid"]+"\t"+dumps(j["positions"])+"\n"for j in data)

def checked():
    data=jobs()
    assert manifest(data)==(HERE/"routing.tsv").read_text()
    return data

def sessions():
    with patch.multiple(archive,checked=checked,WORK=WORK,OUT=OUT,check=limited.check):
        yield from archive.sessions()

if __name__=="__main__":
    p=ArgumentParser()
    a=p.add_mutually_exclusive_group(required=True)
    a.add_argument("--freeze",action="store_true")
    a.add_argument("--models",type=Path)
    a.add_argument("--pack",action="store_true")
    a.add_argument("--nanobot",action="store_true")
    args=p.parse_args()
    if args.freeze:
        content=manifest(jobs())
        with (HERE/"routing.tsv").open("x")as f:f.write(content)
        print(len(checked()),"unique inputs,",sha256(content.encode()).hexdigest())
    elif args.models:
        from local4 import collect
        with patch.object(collect,"checked",checked):
            asyncio.run(collect.run(args.models,False,WORK))
    else:
        with patch.multiple(archive,checked=checked,WORK=WORK,OUT=OUT,check=limited.check):
            if args.pack:archive.pack()
            else:asyncio.run(archive.replay())
