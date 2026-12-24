"""Use the previously sealed report readers. Their original v4.6 inputs stay fixed."""
from hashlib import sha256
import json
import gzip
from unittest.mock import patch

import replay
from rank_inputs import ROOT, SEEDS, PLAN, raw

DEST = ROOT / "work.nosync/masked-ranks"

def collect():
    assert __debug__ and replay.duckdb.__version__ == "2.0.1"
    replay.check_files()
    for item in (ROOT / "masked/rank.sha256").read_text().splitlines():
        digest, name = item.split("  ")
        assert sha256((ROOT / name).read_bytes()).hexdigest() == digest
    assert PLAN.read_text() == raw()
    DEST.mkdir(exist_ok=True)
    trial = replay.trial
    def run(src, script, records, tables, seconds):
        return trial(src, script, records, tables, 600)
    for seed in SEEDS:
        for src in sorted(replay.SCHEMA):
            file = DEST / f"{seed}-{src}.json.gz"
            if file.exists():
                continue
            docs = {x["id"]:x for x in replay.read(replay.ROOT/"requests.jsonl") if x["source"] == src}
            groups = {tuple(x["tables"]):x["requests"] for x in replay.read(PLAN) if x["source"] == src}
            assert set(docs) == {i for work in groups.values() for i in work}
            rows = {t:v[0] for t,v in replay.populations(src,seed).items()}
            for names in groups:
                replay.fill(src, {t:rows[t] for t in names})
            ref = replay.control(src, rows, docs)
            print(seed, src, len(groups), "batches", len(ref["problems"]), "gold flags", flush=True)
            with patch.object(replay, "trial", run):
                records = list(replay.perform(src, seed, rows, docs, groups))
            assert len(records) == 8 * len(groups)
            print(seed, src, "exits", sum(bool(r["code"]) for r in records), flush=True)
            blob = json.dumps(dict(runs=records, **ref), sort_keys=True, allow_nan=False).encode()
            file.with_suffix(".part").write_bytes(gzip.compress(blob, mtime=0))
            file.with_suffix(".part").replace(file)

if __name__ == "__main__":
    collect()
