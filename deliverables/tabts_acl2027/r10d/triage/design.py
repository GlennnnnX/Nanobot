"""Make the retrieval design from solver-only neural scores, then attach labels for cross-validation."""
from collections import Counter,defaultdict
import csv
from hashlib import sha256
import json
from math import log
from pathlib import Path
import re
from zipfile import ZipFile

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
FOLDER=ROOT/"work.nosync/triage/original"
OUT=ROOT/"results/triage"
FIXED=("bm25","bge","e5","cross")
LABELS=("named","declared","kept")


def words(s):
    return re.findall("[a-z0-9]+",s.lower())


def bm25(docs,queries):
    counts=[Counter(words(t))for t in docs]
    n=len(counts)
    lengths=[sum(d.values())for d in counts]
    means=sum(lengths)/n
    df=Counter(k for d in counts for k in d)
    idf={k:log(1+(n-c+.5)/(c+.5))for k,c in df.items()}
    def score(q,d,length):
        z=1.2*(.25+.75*length/means)
        return sum(idf[k]*2.2*d[k]/(d[k]+z)for k in words(q)if k in d)
    return np.array([[score(q,d,l)for d,l in zip(counts,lengths)]for q in queries])


def lexical(prompts,train,weights):
    phrases=[]
    vocab={}
    for j,p in enumerate(prompts):
        names=words(p)
        hits=Counter(names+[" ".join(w)for w in zip(names,names[1:])])
        phrases.append(hits)
        if train[j]:
            for k in hits:vocab.setdefault(k,len(vocab))
    matrix=np.zeros((len(prompts),len(vocab)))
    for j,hits in enumerate(phrases):
        for k,n in hits.items():
            if k in vocab:matrix[j,vocab[k]]=1+log(n)
    freq=weights[train]@(matrix[train]>0)
    matrix*=1+np.log((1+sum(weights[train]))/(1+freq))
    return gram(matrix)


def gram(matrix):
    scaled=matrix/np.maximum(np.linalg.norm(matrix,axis=1,keepdims=True),1e-12)
    return scaled@scaled.T


def inputs(folder):
    with ZipFile(ROOT/"output/Classic400-v3-inputs-local.zip")as z:
        q=list(map(json.loads,z.read("requests.jsonl").splitlines()))
        schema=json.loads(z.read("schema.json"))
        fk=json.loads(z.read("contract.json"))["foreign_keys"]
    neural={}
    for k in FIXED[1:]:
        with np.load(folder/(k+".npz"),allow_pickle=False)as f:
            a={name:f[name]for name in f.files}
        assert list(a["ids"])==[x["id"]for x in q]
        assert list(a["inputs"])==[sha256(x["prompt"].encode()).hexdigest()for x in q]
        assert list(zip(a["position"],a["tables"]))==[(j,t)for j,r in enumerate(q)for t in schema[r["source"]]]
        print(k,max(a["lengths"]),sum(a["lengths"]>512))
        neural[k]=a
    sets={}
    for src,tables in schema.items():
        ids=np.array([j for j,r in enumerate(q)if r["source"]==src])
        keys=[q[j]["id"]for j in ids]
        prompts=[q[j]["prompt"]for j in ids]
        docs=[(t+" "+" ".join(x.split()[0]for x in v.split(", "))).replace("_"," ")for t,v in tables.items()]
        scores=[bm25(docs,prompts)]
        for n in FIXED[1:]:
            a=neural[n]
            score=a["score"][np.isin(a["position"],ids)].reshape(len(keys),len(tables))
            scores.append(score)
        parent={p for t in tables for k,p,f in fk.get(t,[])}
        flags=np.array([[(t in parent),(t in fk),(t in parent and t in fk)]for t in tables],dtype=float)
        sets[src]=dict(keys=keys,prompts=prompts,tables=list(tables),scores=np.stack(scores,axis=2),
            flags=flags,bge=gram(neural["bge"]["embeddings"][ids].astype(float)),
            e5=gram(neural["e5"]["embeddings"][ids].astype(float)))
    return sets


def labels():
    with ZipFile(ROOT/"output/Classic400-v3-evaluator-local.zip")as z:
        rows={v["id"]:v for v in csv.DictReader(z.read("inventory.csv").decode().splitlines())}
        pairs=defaultdict(set)
        for x in map(json.loads,z.read("audit/witnesses.jsonl").splitlines()):
            pairs[x["id"]].add(x["axis"])
        meta={r["id"]:r for r in map(json.loads,z.read("audit/reductions.jsonl").splitlines())}
    with (ROOT/"results/necessity/classic2-metadata.csv").open()as f:
        old={r["id"]:r["given"].split()for r in csv.DictReader(f)}
    for i,v in rows.items():
        q=meta[i]
        assert pairs[i]==set(q["kept"])
        decl=old.get(i,q["kept"])
        values=["meter_readings_benchmark"if t=="meter_readings"else t for t in decl]
        assert set(q["kept"])<=set(values)<=set(q["named"])
        v.update(declared=values,kept=q["kept"],named=q["named"])
    assert len(pairs)==400 and sum(map(len,pairs.values()))==1010
    return rows


def build():
    for line in Path("triage/before.sha256").read_text().splitlines():
        d,p=line.split("  ")
        assert sha256((ROOT/p).read_bytes()).hexdigest()==d
    sets=inputs(FOLDER)
    target=labels()
    assert len({r["family"]for r in target.values()})==30
    for name in ("sql_group","answer_group"):
        by={}
        for r in target.values():
            assert by.setdefault(r[name],(r["family"],r["source"]))==(r["family"],r["source"])
    for src,x in sets.items():
        prompts=x.pop("prompts")
        records=[target[i]for i in x["keys"]]
        for name in ("sql_group","answer_group","family"):
            x[name]=np.array([r[name]for r in records])
        for lab in LABELS:
            x[lab]=np.array([[int(t in r[lab])for t in x["tables"]]for r in records])
        weights=1/np.array([Counter(x["sql_group"])[g]for g in x["sql_group"]])
        for fam in sorted(set(x["family"])):
            x["lex_"+fam]=lexical(prompts,x["family"]!=fam,weights)
        np.savez_compressed(OUT/(src+".npz"),**x)
        print(src,len(records),len(x["tables"]),sum(x["kept"].ravel()),flush=True)


if __name__=="__main__":
    build()
