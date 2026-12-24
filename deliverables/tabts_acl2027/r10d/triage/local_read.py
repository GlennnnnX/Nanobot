"""One Nanobot turn per distinct rendered prompt. No network or generated programs."""
from argparse import ArgumentParser
from hashlib import file_digest, sha256
from unittest.mock import patch
import asyncio, socket
from local4 import archive, limited
from local4.packet import dumps
from .repeat import MODELS, BATCHES, WORK, OUT, checked, prompt, ROOT

def sessions(batch):
    with patch.multiple(archive,checked=lambda:checked(batch),WORK=WORK/batch,OUT=OUT/batch,check=limited.check):
        yield from archive.sessions()

def ids(key,model,job):
    tokens=model.tokenize(prompt(key,job["messages"]).encode(),add_bos=False,special=True)
    assert len(tokens)+160<=4096,(key,len(tokens),job["positions"][0])
    if key=="qwen":assert tokens.count(151644)==3 and tokens.count(151645)==2
    else:
        for token,count in (("system",1),("user",1),("assistant",1),("end",2)):
            code,=model.tokenize(("<|"+token+"|>").encode(),add_bos=False,special=True)
            assert tokens.count(code)==count
    return tokens

def phi(model,job):
    t=ids("phi",model,job)
    result=model.create_completion(t,max_tokens=160,temperature=0,top_k=1,repeat_penalty=1.0,
                        stop=["<|end|>","<|endoftext|>"],seed=48116,echo=False)
    item,=result["choices"]
    assert result["usage"]["prompt_tokens"]==len(t)
    return dict(uid=job["uid"],tokens=sha256(dumps(t).encode()).hexdigest(),answer=item["text"],
                usage=result["usage"],finish=item["finish_reason"])

def run(batch,action):
    key=batch[:-2]
    name,digest,folder=MODELS[key]
    home=ROOT/"work.nosync"/folder
    get=lambda:checked(batch)
    if action=="pack":
        with patch.multiple(archive,checked=get,WORK=WORK/batch,OUT=OUT/batch,check=limited.check):
            archive.pack()
        return
    from local4 import collect
    if action=="replay":
        with patch.multiple(archive,sessions=lambda:sessions(batch)),patch.object(collect,"MODEL",name):
            asyncio.run(archive.replay())
        return
    def model(f):
        import llama_cpp
        src=f/(name+".gguf")
        assert llama_cpp.__version__=="0.3.16"
        with src.open("rb")as h:assert file_digest(h,"sha256").hexdigest()==digest
        vocab=action=="tokens"
        if not vocab:assert llama_cpp.llama_supports_gpu_offload()
        return llama_cpp.Llama(model_path=str(src),n_ctx=4096,n_batch=512,n_gpu_layers=0 if vocab else -1,
            seed=48116,n_threads=2,n_threads_batch=2,vocab_only=vocab,verbose=False)
    with patch.object(socket.socket,"connect",collect.offline),patch.object(socket,"getaddrinfo",collect.offline):
        if action=="tokens":
            lm=model(home)
            examples=get()
            by={}
            for j in examples:
                kind=j["positions"][0][0]
                n=len(ids(key,lm,j))
                by[kind]=max(n,by.get(kind,0))
                if key=="qwen":assert len(collect.tokens(lm,j))==n
            print("Maximum tokens",by)
        elif action=="pilot":
            lm=model(home)
            msg=[dict(role="system",content="Return a JSON array only."),
                 dict(role="user",content="List the table names in this schema. roads(id, town), buses(id, passengers).")]
            print((collect.infer if key=="qwen"else phi)(lm,dict(uid="pilot",messages=msg)))
        else:
            with patch.multiple(collect,MODEL=name,local=model,checked=get,
                                tokens=lambda m,j:ids(key,m,j),infer=collect.infer if key=="qwen"else phi):
                asyncio.run(collect.run(home,False,WORK/batch))

if __name__=="__main__":
    assert __debug__
    p=ArgumentParser()
    p.add_argument("batch",choices=BATCHES)
    p.add_argument("action",choices=("tokens","pilot","collect","pack","replay"))
    args=p.parse_args()
    run(args.batch,args.action)
