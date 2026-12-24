"""TabTS 5.0 selection interface. Contains no solutions, queries or data rows."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse,json

HERE=Path(__file__).resolve().parent
COUNT={"core":400,"policy":1596}

def dumps(x):
    return json.dumps(x,allow_nan=False,separators=(",",":"))

def ticket(packet):
    return sha256(dumps(packet).encode()).hexdigest()

def unique(items):
    if len(dict(items))!=len(items):raise ValueError("repeated key")
    return dict(items)

def packets(task):
    expected={"task","prompt","guide","schema","source"}
    expected.update({"contract"}if task=="core"else {"common_rules","eligibility","export_policy"})
    with (HERE/(task+".jsonl")).open()as f:
        for line in f:
            p=json.loads(line,object_pairs_hook=unique)
            if set(p)!=expected:raise ValueError("unexpected packet")
            yield p

def decode(raw,schema):
    try:x=json.loads(raw)
    except (ValueError,RecursionError):return "invalid"
    if x is None:return "abstain"
    if type(x)is list and all(type(t)is str and t in schema for t in x)and len(x)==len(set(x)):return "submitted"
    return "invalid"

def check(task,path):
    expected={ticket(p):p["schema"]for p in packets(task)}
    if len(expected)!=COUNT[task]:raise ValueError("input count")
    counts=Counter()
    with path.open()as f:
        for n,line in enumerate(f,1):
            r=json.loads(line,object_pairs_hook=unique)
            if (type(r)is not dict or set(r)!={"ticket","raw"}or type(r["ticket"])is not str
                or type(r["raw"])is not str or r["ticket"] not in expected):
                raise ValueError(f"bad, foreign or duplicate record on line {n}")
            counts[decode(r["raw"],expected.pop(r["ticket"]))]+=1
    if expected:raise ValueError(f"missing {len(expected)} records")
    return dict(counts)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task",choices=COUNT)
    parser.add_argument("--check",type=Path,help="check a response log instead of emitting an empty log")
    a=parser.parse_args()
    if a.check:print(dumps(check(a.task,a.check)))
    else:
        for p in packets(a.task):print(dumps(dict(ticket=ticket(p),raw="")))
