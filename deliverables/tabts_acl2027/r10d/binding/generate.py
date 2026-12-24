"""Local TAPEX value-only reader. No answer columns or gold values in generation inputs."""
from argparse import ArgumentParser
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from time import monotonic
import json
import re

from states.archive import save,encode
from .reader import load_keys
from .source import digest
from .reorder import layouts,ALL


def canonical(s):
    t=" ".join(s.casefold().split())
    return Decimal(t)if re.fullmatch(r"[+-]?[0-9]+(?:[.][0-9]+)?",t)else t


def jobs():
    for v in ALL:
        for q in (0,1):
            yield v,q,"display"
            if v=="source"or v.startswith("value"):
                yield v,q,"sorted"


def checkpoint(root):
    for line in Path(__file__).with_name("tapex-models.sha256").read_text().splitlines():
        h,f=line.split()
        with (root/f).open("rb")as fp:
            m=sha256()
            while buf:=fp.read(1048576):
                m.update(buf)
            assert m.hexdigest()==h
    return root/"tapex-base"


def reader(root):
    import pandas as pd
    import torch
    from transformers import BartForConditionalGeneration,TapexTokenizer
    torch.set_num_threads(3)
    torch.manual_seed(48116)
    torch.use_deterministic_algorithms(True)
    path=checkpoint(root)
    tok=TapexTokenizer.from_pretrained(path,local_files_only=True)
    model=BartForConditionalGeneration.from_pretrained(path,local_files_only=True,weights_only=True).eval()
    assert tok.max_cell_length==15 and model.config.max_position_embeddings==1024
    print(sum(p.numel()for p in model.parameters()),"parameters",flush=True)

    @torch.inference_mode()
    def answer(k,t):
        views=layouts(k,t["rows"])
        clipped=any(len(tok.tokenize(s))>15 for s in {v for row in t["rows"]for v in row})
        preds=[]
        for v,q,m in jobs():
            x=views[v]
            table=pd.DataFrame(sorted(x)if m=="sorted"else x,columns=t["header"])
            pack=tok(table=table,query=t["questions"][q],return_tensors="pt",truncation=False)
            n=pack["input_ids"].size(1)
            assert pack["input_ids"][0,-1]==tok.eos_token_id
            if n>1024:
                pack={k:torch.cat([z[:,:1023],z[:,-1:]],dim=1)for k,z in pack.items()}
            ans=model.generate(**pack,max_new_tokens=64,num_beams=4,do_sample=False)
            text=tok.batch_decode(ans,skip_special_tokens=True,clean_up_tokenization_spaces=False)[0].strip()
            preds.append(dict(view=v,q=q,layout=m,tokens=n,length=ans.size(1)-1,
                              input=digest(pack["input_ids"].tolist()),text=text))
        return dict(uid=k["uid"],clipped=int(clipped),predictions=preds)
    return answer


def run(inputs,dest,split,root,smoke):
    infer=reader(root)
    loc=dest/(split+"-tapex")
    loc.mkdir(parents=True,exist_ok=True)
    start=monotonic()
    for n,(k,t)in enumerate(load_keys(inputs,split),1):
        f=loc/(k["uid"]+".json")
        if f.exists()and not smoke:
            continue
        x=infer(k,t)
        if smoke:
            print(n,len(x["predictions"]),round(monotonic()-start,1),flush=True)
            if n==3:
                break
            continue
        tmp=f.with_suffix(".new")
        tmp.write_text(encode(x))
        tmp.replace(f)
        if n%20==0 or n<=3:
            print(n,round(monotonic()-start,1),flush=True)
    print(split,n,round(monotonic()-start,1))


def masked(inputs,dest,split):
    for k,t in load_keys(inputs,split):
        path=dest/(split+"-tapex")/(k["uid"]+".json")
        item=json.loads(path.read_text())
        assert item["uid"]==k["uid"]
        rank={s:i for i,s in enumerate(sorted({v for row in t["rows"]for v in row}))}
        assert [[rank[v]for v in row]for row in t["rows"]]==k["ranks"]
        relaxed={}
        item["groups"]=[relaxed.setdefault(canonical(v),i)for v,i in rank.items()]
        for p in item["predictions"]:
            text=p.pop("text")
            p.update(rank=rank.get(text,-1),relaxed=relaxed.get(canonical(text),-1),response=digest(text),empty=int(not text))
        yield item


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("inputs",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("split",choices=("train","test","dev"))
    p.add_argument("--models",type=Path)
    p.add_argument("--smoke",action="store_true")
    a=p.parse_args()
    assert (a.split=="train")==a.smoke
    if a.models:
        run(a.inputs,a.dest,a.split,a.models,a.smoke)
    else:
        save(a.dest/(a.split+"-tapex.jsonl.gz"),masked(a.inputs,a.dest,a.split))
