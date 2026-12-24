"""Recreate the frozen sample before shuffling for each reader session."""
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
from random import Random
import csv,json
from triage.repeat import pairs
from switch.score import cases
from classic.grade import read

ROOT=Path(__file__).resolve().parents[1]
HERE=ROOT/"validation50"
VERSION="TabTS-5.0-8537"

def digest(data):
    return sha256(data).hexdigest()

def source():
    labels={r["id"]:r["kept"]for r in read(ROOT/"audit/reductions.jsonl")}
    meta={r["id"]:r for r in csv.DictReader((ROOT/"inventory.csv").read_text().splitlines())}
    # The archived labels are shared across text editions. All packets below are 5.0.
    coverage=cases("4.6")
    core,messages={},{}
    for route,_,packet in pairs():
        i=route[1]
        if len(route)==2:
            core[i]=(packet,labels[i],meta[i]["family"],meta[i]["sql_group"])
        else:
            messages[coverage[i]["input"][route[2]]]=packet
