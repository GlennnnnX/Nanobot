"""Encode the oversize source with the unchanged tokenizer and record unrepresentable inputs."""
from argparse import ArgumentParser
from pathlib import Path
import json
import warnings

from states.archive import encode
from .reader import load_keys,model_path,jobs
from .reorder import layouts,gold

TABLE="1-16796625-1"


def collect(home,root,dest):
    import pandas as pd
    from transformers import TapasTokenizer
    paths=[model_path(root,m)for m in ("sqa","wiki")]
    for name in ("vocab.txt","tokenizer_config.json","special_tokens_map.json"):
        assert (paths[0]/name).read_bytes()==(paths[1]/name).read_bytes()
    for path in paths:
        assert json.loads((path/"config.json").read_text())["type_vocab_sizes"][4:6]==[256,256]
    warnings.filterwarnings("ignore",category=FutureWarning,module="transformers.models.tapas.tokenization_tapas")
    tokenizer=TapasTokenizer.from_pretrained(paths[0],local_files_only=True)
    (k,t),=[(a,b)for a,b in load_keys(home,"test")if a["table"]==TABLE]
    views=layouts(k,t["rows"])
    todo=list(jobs(k,t))+[(v,q,"display",list(range(len(t["rows"]))))for v in ("order0","order1")for q in range(2)]
    data=[]
    for v,q,layout,order in todo:
        x=pd.DataFrame([views[v][i]for i in order],columns=t["header"])
        req=tokenizer(table=x,queries=t["questions"][q],truncation="drop_rows_to_fit",max_length=512)
        seq=req["token_type_ids"]
        peak=max(max(z[4:6])for z in seq)
        assert peak>=256
        cells={(order[r-1],c-1)for s,c,r,*_ in seq if s and c*r}
        data.append(dict(view=v,q=q,layout=layout,peak=peak,tokens=len(seq),seen=len(cells),
                         visible=int(tuple(gold(k,v,q))in cells)))
        print(len(data),v,q,layout,peak,len(seq),flush=True)
    with dest.open("x")as f:
        f.write(encode(dict(uid=k["uid"],predictions=data)))


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("inputs",type=Path)
    p.add_argument("models",type=Path)
    p.add_argument("dest",type=Path)
    a=p.parse_args()
    collect(a.inputs,a.models,a.dest)
