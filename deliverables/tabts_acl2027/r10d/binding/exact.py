"""Re-express retained equality predicates in controlled English with a reversible grammar."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch
import json

from grounding.wiki import corpus,normalize
from states.archive import read,save
from . import challenge
from .reader import load_keys
from .reorder import layouts,gold
from .source import OUT,typed,displayed,digest

COUNT=dict(train=3911,dev=571,test=1070)


def filters(home,split):
    with corpus(home,split)as(db,tables,queries):
        for k in read(OUT/(split+"-keys.jsonl.gz")):
            table=tables[k["table"]]
            clauses=[normalize(table,queries[i]["sql"])for i in k["indices"]]
            if any(op for query in clauses for j,op,val in query):
                continue
            x=displayed(typed(db,table))
            predicates=[]
            for query in clauses:
                parts=[]
                for j,op,val in query:
                    value=str(float(val))if table["types"][j]=="real"else str(val)
                    literals={k["ranks"][i][j]for i,row in enumerate(x)if row[j]==value}
                    rank,=literals
                    assert value.strip()
                    parts.append([j,rank])
                predicates.append(parts)
            yield dict(uid=k["uid"],where=predicates)


def phrase(names,vocab,j,conditions):
    def quote(s):
        return json.dumps(s,ensure_ascii=False)
    cond=" and ".join(quote(names[c])+" is "+quote(vocab[x])for c,x in conditions)
    return "What is the value of "+quote(names[j])+" in the row where "+cond+"?"


def parse(t,q):
    text=q
    def skip(prefix):
        nonlocal text
        assert text.startswith(prefix)
        text=text[len(prefix):]
    def string():
        nonlocal text
        value,n=json.JSONDecoder().raw_decode(text)
        text=text[n:]
        assert type(value)is str
        return value
    skip("What is the value of ")
    j=t["header"].index(string())
    skip(" in the row where ")
    keep=set(range(len(t["rows"])))
    while True:
        c=t["header"].index(string())
        skip(" is ")
        val=string()
        keep={i for i in keep if t["rows"][i][c]==val}
        if text=="?":
            break
        skip(" and ")
    r,=keep
    return [r,j]


def entries(split,home=None,seed=None):
    assert seed is None
    sources=load_keys(home,split)if home else ((k,None)for k in read(OUT/(split+"-keys.jsonl.gz")))
    conditions={x["uid"]:x["where"]for x in read(OUT/(split+"-filters.jsonl.gz"))}
    assert len(conditions)==COUNT[split]
    for k,t in sources:
        if k["uid"]not in conditions:
            continue
        names=t["header"]if t else ["Field "+str(j)for j in range(len(k["ranks"][0]))]
        assert len(set(names))==len(names)and all(s.strip()for s in names)
        vocab=sorted({v for row in t["rows"]for v in row})if t else [
                "V"+str(r)for r in range(max(map(max,k["ranks"]))+1)]
        rendered=[[vocab[x]for x in row]for row in k["ranks"]]
        if t:
            assert rendered==t["rows"]
        pair=conditions.pop(k["uid"])
        questions=[phrase(names,vocab,k["column"],clause)for clause in pair]
        overlap=any(k["ranks"][r][k["column"]]==rank for u,clause in enumerate(pair)
                    for r in (k["positions"][u],k["positions"][2])for j,rank in clause)
        uid=digest(["literal",bool(t),k["uid"]])
        yield dict(k,uid=uid,parent=k["uid"],overlap=int(overlap)),dict(header=names,rows=rendered,questions=questions)
    assert not conditions


def check(split,inputs):
    n=overlap=0
    for k,t in entries(split,inputs):
        for v,x in layouts(k,t["rows"]).items():
            for j,text in enumerate(t["questions"]):
                assert parse(dict(header=t["header"],rows=x),text)==gold(k,v,j)
        overlap+=k["overlap"]
        n+=1
    assert n==COUNT[split]
    print(split,n,14*n,"surface targets verified",overlap,"groups with a literal also in an answer",flush=True)


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--inputs",type=Path,help="Omit for self-contained symbolic tables")
    p.add_argument("--split",choices=COUNT,default="test")
    p.add_argument("--text",action="store_true")
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument("--source",type=Path,help="Extract the predicates from the external WikiSQL archive")
    g.add_argument("--check",action="store_true")
    g.add_argument("--export",type=Path)
    g.add_argument("--oracle",type=Path)
    g.add_argument("--grade",type=Path)
    a=p.parse_args()
    if a.source:
        for s in COUNT:
            data=list(filters(a.source,s))
            assert len(data)==COUNT[s]
            save(OUT/(s+"-filters.jsonl.gz"),data)
    elif a.check:
        for s in COUNT:
            check(s,a.inputs)
    else:
        with patch.object(challenge,"entries",entries):
            if a.export:
                challenge.export(a.split,a.inputs,None,a.export)
            elif a.oracle:
                challenge.oracle(a.split,a.inputs,None,a.text,a.oracle)
            else:
                print(json.dumps(challenge.grade(a.split,a.inputs,None,a.text,a.grade)))
