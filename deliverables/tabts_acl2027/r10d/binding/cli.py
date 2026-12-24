"""Export isolated WikiSQL requests or grade replies using ranks and locations only."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean
import json

from dialogue.cli import valid
from task.cli import read as lines
from states.archive import read,encode
from .reader import load_keys
from .source import OUT,digest
from .reorder import layouts,ALL,gold
from .joint import scores


def jobs(key):
    for view in ALL:
        for q in (0,1):
            yield digest(["one",53,key["uid"],view,q])[:24],view,q


def export(home,split,directory):
    directory.mkdir(parents=True,exist_ok=False)
    inputs={}
    tables={}
    for k,t in load_keys(home,split):
        for v,x in layouts(k,t["rows"]).items():
            name=digest([t["header"],x])[:24]
            tables[name]=dict(table=name,header=t["header"],rows=x)
            for i,view,q in jobs(k):
                if view==v:
                    assert i not in inputs
                    inputs[i]=dict(id=i,table=name,question=t["questions"][q])
    for name,d in [("tables",tables),("requests",inputs)]:
        with (directory/(name+".jsonl")).open("x")as f:
            f.writelines(encode(d[i])for i in sorted(d))


def grade(split,answers):
    submitted={}
    for o in lines(answers):
        if type(o)!=dict or set(o)!={"id","cells"}or type(o["id"])!=str or o["id"]in submitted:
            raise ValueError("Expected unique id and cells")
        submitted[o["id"]]=o["cells"]
    count=len(submitted)
    data=[]
    for k in read(OUT/(split+"-keys.jsonl.gz")):
        n,m=len(k["ranks"]),len(k["ranks"][0])
        answers={}
        for i,v,q in jobs(k):
            a=submitted.pop(i,None)
            answers[v,q]=a if valid(a,n,m,False)else []
        data.append(scores(layouts(k,k["ranks"]),k,answers))
    if submitted:
        raise ValueError("Unknown ID")
    fields="source value order move separate all extra only_value only_order point cell_source cell_point cell_separate cell_all".split()
    return dict(split=split,received=count,expected=len(data)*14,tables=len(data),
                **{k:round(mean(z[k]for z in data),8)for k in fields})


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--inputs",type=Path,help="Local data produced by binding.source with --keep-inputs")
    p.add_argument("--split",choices=("train","dev","test"),default="test")
    task=p.add_mutually_exclusive_group(required=True)
    task.add_argument("--export",type=Path)
    task.add_argument("--grade",type=Path)
    task.add_argument("--oracle",type=Path)
    a=p.parse_args()
    if a.export:
        if not a.inputs:
            p.error("Pass --inputs for export")
        export(a.inputs,a.split,a.export)
    elif a.grade:
        print(json.dumps(grade(a.split,a.grade)))
    else:
        with a.oracle.open("x")as f:
            for k in read(OUT/(a.split+"-keys.jsonl.gz")):
                for i,v,q in jobs(k):
                    f.write(encode(dict(id=i,cells=[gold(k,v,q)])))
