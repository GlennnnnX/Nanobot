"""Private dispatch for independent packets. The export dates are fixed across wordings."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import json
from . import cards

ARCHIVE=cards.BASE/"output/Classic400-v4.7-selection-local.zip"
FIXED="f5bbae5b1901d827061e9bb9a3ab7a8a496e1d2ecb967a5e465b22ceb15bb0b1"

def packets(edition):
    if edition=="4.6":
        yield from cards.packets()
        return
    if edition!="4.7":raise ValueError(edition)
    assert sha256(ARCHIVE.read_bytes()).hexdigest()==FIXED
    with ZipFile(ARCHIVE)as z:
        requests={q["id"]:q for q in map(json.loads,z.read("requests.jsonl").splitlines())}
        guide=z.read("GUIDE.md").decode().rstrip()
        rules=json.loads(z.read("contract.json"))
        schemas=json.loads(z.read("schema.json"))
    for i,k,p in cards.packets():
        q=requests[i]
        src=q["source"]
        common=cards.common(src,schemas[src],rules)
        assert (src,schemas[src],common)==(p["source"],p["schema"],p["common_rules"])
        assert cards.eligibility(src,q["prompt"])==p["eligibility"]
        common["notes"].append(rules["notes"][10])
        assert "signed 32-bit" in common["notes"][-1]
        yield i,k,dict(p,prompt=q["prompt"],guide=guide,common_rules=common)

def routes(edition):
    seen=set()
    for i,k,p in packets(edition):
        raw=json.dumps(p,separators=(",",":"),allow_nan=False)
        ticket=sha256(raw.encode()).hexdigest()
        assert ticket not in seen and i not in raw
        seen.add(ticket)
        yield ticket,(i,k),p
    assert len(seen)==1596

def export(edition,path):
    with path.open("x")as f:
        for ticket,_,p in sorted(routes(edition)):
            f.write(json.dumps(dict(ticket=ticket,packet=p),separators=(",",":"))+"\n")

if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("edition",choices=("4.6","4.7"))
    parser.add_argument("path",type=Path)
    a=parser.parse_args()
    export(a.edition,a.path)
