"""Frozen encoders on the 1,616 authorized question wordings, with no reference fields."""
from pathlib import Path
from zipfile import ZipFile
from unittest.mock import patch
import json
import socket
import sys
import torch
from triage import encode

def run(models,folder):
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    path=folder/"queries.zip"
    with ZipFile(path) as z:
        assert set(z.namelist())=={"requests.jsonl","schema.json","descriptions.json"}
        descriptions=json.loads(z.read("descriptions.json"))
    seen={t:text for base in descriptions.values() for t,text in base.items()}
    assert len(seen)==36
    plain=encode.describe
    def richer(t,cols): return plain(t,cols)+" "+seen[t]
    with patch.object(socket.socket,"connect",encode.deny),patch.object(socket,"getaddrinfo",encode.deny):
        for name,docs,models_to_run in (("names",plain,("bge","e5","cross")),("context",richer,("bge","e5"))):
            dest=folder/name
            dest.mkdir(exist_ok=True)
            with patch.object(encode,"describe",docs):
                for model in models_to_run:
                    if not (dest/(model+".npz")).exists():
                        encode.run(model,models,path,dest)

if __name__=="__main__":run(*map(Path,sys.argv[1:]))
