"""Run both frozen schedules in one pass, retaining failures at the rank limit."""
from argparse import ArgumentParser
from pathlib import Path
from time import monotonic
import json

from dialogue.model import engine
from dialogue.replace import lengths
from states.archive import save,encode
from .limits import TABLE
from .reader import model_path,load_keys,compute,pack,READERS
from .reorder import layouts,gold


def collect(inputs,dest,split,reader,root):
    from transformers import TapasTokenizer
    path=model_path(root,reader)
    tok=TapasTokenizer.from_pretrained(path,local_files_only=True)
    tables={}
    infer=engine(path,tables)
    folder=dest/(split+"-"+reader)
    folder.mkdir(exist_ok=True,parents=True)
    start=monotonic()
    for n,(k,t)in enumerate(load_keys(inputs,split),1):
        f=folder/(k["uid"]+".json")
        if f.exists()or k["table"]==TABLE:
            continue
        local={v:dict(header=t["header"],rows=x)for v,x in layouts(k,t["rows"]).items()}
        ids={v:k["uid"]+"-"+v for v in local}
        tables.update({ids[v]:z for v,z in local.items()})
        def call(v,order,text,prior):
            return infer(ids[v],order,text,prior)
        record=compute(tok,call,local,k,t)
        order=tuple(range(len(t["rows"])))
        perms=[]
        for v in ("order0","order1"):
            for q,text in enumerate(t["questions"]):
                cells,seen,tokens=call(v,order,text,frozenset())
                visible=True
                if seen<len(order)*len(t["header"]):
                    sizes=lengths(tok,local[v],text)
                    assert len(sizes)==seen
                    visible=bool(sizes[tuple(gold(k,v,q))])
                perms.append(dict(view=v,q=q,cells=cells,seen=seen,tokens=tokens,visible=int(visible)))
        tables.clear()
        tmp=f.with_suffix(".new")
        tmp.write_text(encode(dict(record,permutations=perms)))
        tmp.replace(f)
        if n%25==0:
            print(reader,split,n,round(monotonic()-start,1),flush=True)
    print(reader,split,n,round(monotonic()-start,1),flush=True)


def finalize(inputs,dest,split,reader):
    folder=dest/(split+"-"+reader)
    order=[]
    for k,t in load_keys(inputs,split):
        f=folder/(k["uid"]+".json")
        if k["table"]==TABLE:
            limits=json.loads((dest/"limits.json").read_text())
            assert k["uid"]==limits["uid"] and split=="test"
            first=[]
            second=[]
            for z in limits["predictions"]:
                assert z.pop("peak")>=256
                if z["view"].startswith("order"):
                    del z["layout"]
                    second.append(dict(z,cells=[]))
                else:
                    first.append(dict(z,cells=[]))
            assert (len(first),len(second))==(16,4)
            row=dict(uid=k["uid"],predictions=first,permutations=second)
            if f.exists():
                assert json.loads(f.read_text())==row
            else:
                f.write_text(encode(row))
        x=json.loads(f.read_text())
        assert x["uid"]==k["uid"] and len(x["predictions"])==16 and len(x["permutations"])==4
        order.append(dict(uid=k["uid"],predictions=x["permutations"]))
    pack(inputs,split,reader,dest)
    save(dest/(split+"-"+reader+"-order.jsonl.gz"),order)
    print(split,reader,len(order),"sets of twenty requests")


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("inputs",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("split",choices=("dev","test"))
    p.add_argument("reader",choices=READERS)
    p.add_argument("--models",type=Path)
    a=p.parse_args()
    if a.models:
        collect(a.inputs,a.dest,a.split,a.reader,a.models)
    else:
        finalize(a.inputs,a.dest,a.split,a.reader)
