"""Regrade both independent reconstructions. Do not run or repair submitted code."""
from pathlib import Path
import csv,json
from classic.grade import read,grade
from classic.t4 import dispatch

folder=Path("reconstructions")
base={x["id"]:x for x in read(Path("reference.jsonl"))}
other={x["id"]:x["answer"]for x in read(folder/"expected.jsonl")}
choice={x["id"]:set(x["kept"])for x in read(Path("audit/reductions.jsonl"))}
packets=dict(dispatch.tasks(Path("."),"selection"))
with (folder/"paired.csv").open()as h:
    expected={(r["world"],r["id"]):r for r in csv.DictReader(h)}
assert len(choice)==len(base)==len(other)==len(packets)==400
for world in ("first","new","new-reverse"):
    correct={}
    for trial in ("a","b"):
        files=sorted((folder/trial/world).glob("*.jsonl"))
        assert len(files)==3
        found=set()
        outputs=set()
        tables=set()
        for f in files:
            for r in read(f):
                i=r["id"]
                assert i not in found
                found.add(i)
                row=expected[world,i]
                y=base[i].copy()
                if world!="first":y["answer"]=other[i]
                ans,_=dispatch.reply(i,{"task":dispatch.ANSWER},json.dumps(r["answer"]))
                t,flag=dispatch.reply(i,packets[i],json.dumps(r["tables"]))
                passed=grade(y,ans["answer"])
                picked=flag=="submitted"and set(t["tables"])==choice[i]
                assert passed==int(row["answer_"+trial])and picked==int(row["label_"+trial])
                if passed:outputs.add(i)
                if picked:tables.add(i)
        assert found==base.keys()
        correct[trial]=outputs
        print(world,trial,"sets",len(tables),"rows",len(outputs))
    print(world,"common failures",len(base.keys()-correct["a"]-correct["b"]))
