"""Recreate every fixed-ranker condition and collapse only identical selections."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
FEATURES = ROOT / "work.nosync/triage"
PLAN = ROOT / "masked/rank-inputs.jsonl"
MODELS = ("bm25", "bge", "e5", "cross")
SEEDS = (8219, 8221)

def choices():
    groups = defaultdict(lambda: defaultdict(list))
    for src in ("azure-pdm","bdg2","rel-event","rel-f1","rel-hm","rel-stack"):
        labels = {}
        for version, folder in (("4.6","graded"), ("5.0","revision50")):
            with np.load(FEATURES / folder / ("results/triage/" + src + ".npz"), allow_pickle=False) as archive:
                tables = list(map(str, archive["tables"]))
                pred = archive["scores"]
                needed = archive["kept"]
                for i, uid in enumerate(map(str, archive["keys"])):
                    gold = tuple(sorted(t for t,v in zip(tables,needed[i]) if v))
                    if version == "4.6":
                        labels[uid] = gold
                        groups[src,tuple(sorted(tables))][uid].append("full")
                        groups[src,gold][uid].append("given")
                    assert labels[uid] == gold
                    for name, scores in zip(MODELS, pred[i].T, strict=True):
                        ranked = sorted(tables, key=lambda t: (-round(scores[tables.index(t)],12),
                                        sha256(f"fixed-232/{src}/{t}".encode()).hexdigest()))
                        for b in (2,3,4):
                            groups[src,tuple(sorted(ranked[:b]))][uid].append(f"{version}/{name}/{b}")
    history = defaultdict(set)
    for (src, names), requests in sorted(groups.items()):
        for uid, arms in sorted(requests.items()):
            assert not history[uid].intersection(arms)
            history[uid].update(arms)
        yield dict(source=src, tables=names, requests=requests)
    assert len(history) == 400 and all(len(v) == 26 for v in history.values())

def raw():
    return "".join(json.dumps(g, sort_keys=True, separators=(",",":")) + "\n" for g in choices())

if __name__ == "__main__":
    with PLAN.open("x") as f:
        f.write(raw())
    print("Frozen batches", len(PLAN.read_text().splitlines()))
