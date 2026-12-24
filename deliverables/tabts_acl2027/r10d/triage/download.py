"""Optional replication step. Retrieve only the pinned public model data files."""
from hashlib import sha1,sha256
import json
from pathlib import Path
import subprocess
import sys

MODELS={
 "bge":("BAAI/bge-small-en-v1.5","5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"),
 "e5":("intfloat/e5-small-v2","ffb93f3bd4047442299a41ebb6fa998a38507c52"),
 "cross":("cross-encoder/ms-marco-MiniLM-L6-v2","233902d25c440f23af6f7d6e94d2946bac0bee0a")}
FILES=("config.json","special_tokens_map.json","tokenizer.json","tokenizer_config.json","vocab.txt","model.safetensors")


def fetch(url,path):
    if path.is_file():return
    partial=path.with_suffix(path.suffix+".part")
    subprocess.run(["curl","--fail","--silent","--show-error","--location","--max-time","240",
        "--retry","3","--proto","=https","--output",str(partial),url],check=True)
    partial.replace(path)


def main(root):
    for key,(model,rev)in MODELS.items():
        folder=root/key
        folder.mkdir(parents=True,exist_ok=True)
        fetch(f"https://huggingface.co/api/models/{model}/revision/{rev}?blobs=true",folder/"meta.json")
        meta=json.loads((folder/"meta.json").read_bytes())
        assert meta["id"]==model and meta["sha"]==rev
        files={r["rfilename"]:r for r in meta["siblings"]}
        for name in FILES:
            p=folder/name
            fetch(f"https://huggingface.co/{model}/resolve/{rev}/{name}",p)
            x=files[name]
            raw=p.read_bytes()
            assert len(raw)==x["size"]
            if "lfs"in x:
                assert sha256(raw).hexdigest()==x["lfs"]["sha256"]
            else:
                assert sha1(b"blob %d\0"%len(raw)+raw).hexdigest()==x["blobId"]
            print(key,name,len(raw),sha256(raw).hexdigest(),flush=True)


if __name__=="__main__":
    main(Path(sys.argv[1]))
