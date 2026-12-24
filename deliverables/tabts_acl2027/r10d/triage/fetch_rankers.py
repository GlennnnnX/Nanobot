"""Optional public model data for the two follow-up comparisons. No remote Python."""
from hashlib import sha1, sha256
from pathlib import Path
import json
import sys

from .download import fetch

MODELS = {
    "schema": ("bhargavis/schema-retrieval-bge-small", "f6175e5020d47646227b8743c3eb0921637e3d59",
               ("1_Pooling/config.json", "config_sentence_transformers.json")),
    "rerank": ("Qwen/Qwen3-Reranker-0.6B", "e61197ed45024b0ed8a2d74b80b4d909f1255473",
               ("vocab.json", "merges.txt")),
}
def get(folder, name):
    repo, commit, extra = MODELS[name]
    base = folder / name
    base.mkdir(parents=True,exist_ok=True)
    path = base/"meta.json"
    fetch(f"https://huggingface.co/api/models/{repo}/revision/{commit}?blobs=true",path)
    metadata = json.loads(path.read_bytes())
    assert (metadata["id"],metadata["sha"]) == (repo,commit)
    source = {v["rfilename"]:v for v in metadata["siblings"]}
    for f in ("config.json","tokenizer_config.json","tokenizer.json",*extra,"model.safetensors"):
        item = source[f]
        loc = base/f
        loc.parent.mkdir(exist_ok=True)
        fetch(f"https://huggingface.co/{repo}/resolve/{commit}/{f}",loc)
        size = loc.stat().st_size
        assert size == item["size"]
        h = sha256()
        with loc.open("rb") as file:
            for block in iter(lambda:file.read(4096*1024), b""):
                h.update(block)
        if "lfs" in item:
            assert h.hexdigest() == item["lfs"]["sha256"]
        else:
            assert sha1(b"blob %d\0"%size+loc.read_bytes()).hexdigest() == item["blobId"]
        print(name,f,size,h.hexdigest(),flush=True)

if __name__ == "__main__":
    for name in MODELS:
        get(Path(sys.argv[1]),name)
