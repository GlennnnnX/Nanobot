"""Exact same local runner as the v5.0 replication. Separate dispatch and log roots."""
from argparse import ArgumentParser
from hashlib import sha256
from unittest.mock import patch
from triage import local_read
from .build import HERE,ROOT,OUT,WORK,jobs,manifest

def checked(batch):
    for f in (ROOT/"triage/replication.sha256",HERE/"frozen.sha256"):
        for line in f.read_text().splitlines():
            h,name=line.split("  ")
            assert sha256((ROOT/name).read_bytes()).hexdigest()==h,name
    model=batch[:-2]
    data=jobs(model)
    assert manifest(data)==(HERE/(model+".tsv")).read_text()
    return data

def sessions(model):
    with patch.multiple(local_read,checked=checked,WORK=WORK,OUT=OUT):
        yield from local_read.sessions(model+"50")

if __name__=="__main__":
    assert __debug__
    p=ArgumentParser()
    p.add_argument("model",choices=("phi","qwen"))
    p.add_argument("action",choices=("tokens","collect","pack","replay"))
    args=p.parse_args()
    with patch.multiple(local_read,checked=checked,WORK=WORK,OUT=OUT):
        local_read.run(args.model+"50",args.action)
