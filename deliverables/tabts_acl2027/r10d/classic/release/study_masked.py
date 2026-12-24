"""Bind the masked answers to regenerated selection arms before rescoring."""
from collections import defaultdict
from pathlib import Path
import csv
from classic.t4.score import ROOT,read
from classic.t3.contract import SCHEMA

BASE=Path(__file__).resolve().parents[1]
WORK=BASE/"archive/masked"
OUT=BASE/"results/masked"
SEEDS=(8011,8017,6841)
ORDERS=("ASC","DESC")

def check_files():
    arms=[
        ("all","none","blind"),
        *(("lex",l,b)for b in ("3","blind","k")for l in ("named","declared","kept")),
        ("bm25","none","k"),("bge","none","k")]
    got={}
    for j in read(BASE/"selectqa/plan.jsonl"):
        for a in j["arms"]:
            i=j["id"]
            assert (i,a)not in got
            got[i,a]=j["tables"]
    assert len(got)==4800
    with (BASE/"results/graded/utility/per-request.csv").open()as f:
        for r in csv.DictReader(f):
            k=(r["method"],r["train"],r["budget"])
            if k in arms:assert got.pop((r["id"],arms.index(k)))==sorted(r["chosen"].split())
    assert not got
