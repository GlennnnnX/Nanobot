"""Twelve additional forward decisions with one more donor per eligible table."""
from argparse import ArgumentParser
from pathlib import Path
from time import monotonic
import json

from states.archive import save,encode
from .reader import model_path,READERS
from .challenge import entries
from .reorder import layouts
from .limits import TABLE


def exceeding(k,t,models):
    import pandas as pd
    from transformers import TapasTokenizer
    tokenizer=TapasTokenizer.from_pretrained(model_path(models,"wiki"),local_files_only=True)
    assert k["table"]==TABLE
    data=[]
    for v,rows in layouts(k,t["rows"]).items():
        if v=="source":
            continue
        for q,text in enumerate(t["questions"]):
            seq=tokenizer(table=pd.DataFrame(rows,columns=t["header"]),queries=text,
                          truncation="drop_rows_to_fit",max_length=512)["token_type_ids"]
            peak=max(max(z[4:6])for z in seq)
            assert peak>=256
            data.append(dict(view=v,q=q,cells=[],tokens=len(seq),peak=peak))
            print(v,q,peak,flush=True)
    return dict(uid=k["uid"],predictions=data)


def record(home,dest,split,reader,models):
    from dialogue.model import engine
    tables={}
    infer=engine(model_path(models,reader),tables)
    folder=dest/(split+"-"+reader+"-extra")
    folder.mkdir(exist_ok=True,parents=True)
    start=monotonic()
    for n,(k,t)in enumerate(entries(split,home,107),1):
        f=folder/(k["uid"]+".json")
        if f.exists()or k["table"]==TABLE:
            continue
        data=[]
        order=tuple(range(len(t["rows"])))
        for v,rows in layouts(k,t["rows"]).items():
            if v=="source":
                continue
            name=k["uid"]+"-"+v
            tables[name]=dict(header=t["header"],rows=rows)
            for q,text in enumerate(t["questions"]):
                cells,seen,tokens=infer(name,order,text,frozenset())
                data.append(dict(view=v,q=q,cells=cells,tokens=tokens,peak=0))
        tables.clear()
        tmp=f.with_suffix(".new")
        tmp.write_text(encode(dict(uid=k["uid"],predictions=data)))
        tmp.replace(f)
        if n%50==0:
            print(reader,split,n,round(monotonic()-start,1),flush=True)
    print(reader,split,n,round(monotonic()-start,1))


def pack(dest,split,reader):
    folder=dest/(split+"-"+reader+"-extra")
    for k,_ in entries(split,None,107):
        path=dest/"extra-limits.json"if k["table"]==TABLE else folder/(k["uid"]+".json")
        item=json.loads(path.read_text())
        assert item["uid"]==k["uid"]and len(item["predictions"])==12
        yield item


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("home",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("split",choices=("dev","test"))
    p.add_argument("reader",choices=(*READERS,"limits"))
    p.add_argument("--models",type=Path)
    a=p.parse_args()
    if a.reader=="limits":
        assert a.split=="test"and a.models
        (k,t),=[(k,t)for k,t in entries(a.split,a.home,107)if k["table"]==TABLE]
        result=exceeding(k,t,a.models)
        with (a.dest/"extra-limits.json").open("x")as f:
            f.write(encode(result))
    elif a.models:
        record(a.home,a.dest,a.split,a.reader,a.models)
    else:
        save(a.dest/(a.split+"-"+a.reader+"-extra.jsonl.gz"),pack(a.dest,a.split,a.reader))
