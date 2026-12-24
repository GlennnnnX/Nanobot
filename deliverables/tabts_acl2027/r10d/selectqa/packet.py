"""Freeze a vocabulary and submitted relation lists before generation. No program or score inputs."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import csv,json
from local4.packet import render,dumps

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
INPUT=ROOT/"work.nosync/classic46/practice"
OUT=ROOT/"results/selectqa"
WORK=ROOT/"work.nosync/selectqa"
LIMIT=1536
SYSTEM="""Return one executable read-only DuckDB SQL query. Output only SQL without a fence or prose. Solve the request using the visible tables, with any CTEs you need. The evaluator converts your result into the requested JSON array. Return one ordinary column per named field, using the exact aliases and formatting in the request, never a JSON object or list column. Do not use external data or system tables. If you cannot answer using this schema return null. Example text values show spelling only. Do not hard-code the observed answers or sample names. Rely on the actual data in the database. The calendar is Gregorian. Keys match exactly when the schema links records. Retain duplicate log entries. The query must work with arbitrary row order."""
ARMS=[
 ("all","none","blind"),
 *(("lex",l,"3")for l in ("named","declared","kept")),
 *(("lex",l,b)for b in ("blind","k")for l in ("named","declared","kept")),
 ("bm25","none","k"),("bge","none","k")]
BLOCK=(1,1,1,1,2,2,2,2,2,2,3,3)


def sources():
    schema=json.loads((INPUT/"schema.json").read_text())
    for src,tables in schema.items():
        for table,desc in tables.items():
            samples={col.split()[0]:[]for col in desc.split(",")if "VARCHAR"in col}
            if samples:
                with (INPUT/"tables"/src/(table+".csv")).open()as f:
                    for r in csv.DictReader(f):
                        for key,v in samples.items():
                            if len(v)<3 and r[key]not in v:v.append(r[key])
                        if all(len(v)==3 for v in samples.values()):break
            tables[table]=dict(columns=desc,examples=samples)
    return schema


def choices():
    with (ROOT/"results/graded/utility/per-request.csv").open()as f:
        for r in csv.DictReader(f):
            key=(r["method"],r["train"],r["budget"])
            if key in ARMS:
                yield r["id"],ARMS.index(key),r["chosen"].split()


def plan():
    specs=map(json.loads,(INPUT/"requests.jsonl").read_text().splitlines())
    prompts={q["id"]:q for q in specs}
    guide=(INPUT/"GUIDE.md").read_text().split("* When the task is to select tables")[0].strip()
    schema=sources()
    steps={}
    by={}
    for i,arm,names in choices():
        assert (i,arm)not in steps
        q=prompts[i]
        visible={t:schema[q["source"]][t]for t in sorted(names)}
        p="Shared conventions\n"+guide+"\n\nVisible tables\n"+dumps(visible)+"\n\nRequest\n"+q["prompt"]
        messages=[dict(role="system",content=SYSTEM),dict(role="user",content=p)]
        uid=sha256(render(messages).encode()).hexdigest()
        assert i not in p
        steps[i,arm]=uid
        e=by.setdefault(uid,dict(uid=uid,messages=messages,id=i,tables=sorted(names),arms=[]))
        assert e["id"]==i and e["messages"]==messages
        e["arms"].append(arm)
    assert len(steps)==400*len(ARMS)
    for e in by.values():
        e["arms"].sort()
        e["block"]=min(BLOCK[a]for a in e["arms"])
    return sorted(by.values(),key=lambda q:(q["block"],render(q["messages"])))


def index(batch):
    return "".join(dumps({k:v for k,v in q.items()if k!="messages"})+"\n"for q in batch)


def jobs():
    batch=plan()
    assert index(batch)==(HERE/"plan.jsonl").read_text()
    return batch


if __name__=="__main__":
    batch=plan()
    print(len(batch),Counter(q["block"]for q in batch),len({q["id"]for q in batch}))
    with (HERE/"plan.jsonl").open("x")as f:f.write(index(batch))
