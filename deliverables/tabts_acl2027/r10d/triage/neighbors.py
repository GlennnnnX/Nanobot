"""Export one base and its single-relation changes for all queries, with no table labels."""
import gzip
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/missing"

def write():
    OUT.mkdir(exist_ok=True)
    path = ROOT / "work.nosync"
    schemas = json.loads((path / "classic46/controller/row-schema.json").read_text())
    exported = {}
    for f in sorted((path / "selectqa/expected").glob("*.json")):
        data = json.loads(f.read_bytes())
        assert data["seed"] == 6841 and not data["problems"]
        for uid, answers in data["answers"].items():
            assert uid not in exported and len(answers) == 1 << len(data["tables"])
            exported[uid] = dict(keys=schemas[uid][1], base=answers[0],
                                 variants={t: answers[1 << j] for j, t in enumerate(data["tables"])})
    assert len(exported) == 400
    raw = json.dumps(exported, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    (OUT / "neighbors.json.gz").write_bytes(gzip.compress(raw, mtime=0))

if __name__ == "__main__":
    write()
