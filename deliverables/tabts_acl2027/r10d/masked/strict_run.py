"""Post hoc third interface. Deny a read of any omitted file in the active schema."""
from hashlib import sha256
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import gzip
import json
import shutil
import subprocess
import sys

import replay
from rank_inputs import PLAN, ROOT, SEEDS

HOOK = """
import json,os,runpy,sys
deny={os.path.abspath(p) for p in json.load(open("deny.json"))}
def check(event,args):
    if event=="open" and isinstance(args[0],str) and os.path.abspath(args[0]) in deny:
        print("DENIED",os.path.basename(args[0]),flush=True)
        os._exit(78)
sys.addaudithook(check)
runpy.run_path("solve.py",run_name="__main__")
"""

def trial(src, program, tables, documents, files):
    missing = sorted(set(replay.SCHEMA[src])-set(tables))
    assert missing
    with TemporaryDirectory() as directory:
        wd = Path(directory)
        target = wd/"input"
        for name,columns in replay.SCHEMA.items():
            dest = target/"tables"/name
            dest.mkdir(parents=True)
            for t in columns:
                if name != src or t in tables:
                    (dest/(t+".csv")).write_bytes(files[t] if name==src else replay.encode(name,t,[])[0])
        (target/"requests.jsonl").write_text("".join(json.dumps(q)+"\n" for q in documents))
        (wd/"deny.json").write_text(json.dumps([f"input/tables/{src}/{t}.csv" for t in missing]))
        shutil.copyfile(program,wd/"solve.py")
        try:
            proc = subprocess.run([sys.executable,"-IB","-c",HOOK],cwd=wd,timeout=600,
                    env={"HOME":directory,"TMPDIR":directory,"LC_ALL":"C"},
                    stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        except subprocess.TimeoutExpired:
            return dict(code=124)
        if proc.returncode==78:
            denied = proc.stdout.decode().splitlines()[-1]
            assert denied in [f"DENIED {t}.csv" for t in missing]
            return dict(code=78,denied=denied[7:-4])
        if proc.returncode:
            return dict(code=proc.returncode)
        return dict(code=0,answers={v["id"]:v["answer"] for v in replay.read(wd/"blind.jsonl")})

def collect(kind, seeds, src, dest):
    docs, groups = replay.inputs(src)
    if kind=="fixed":
        groups = {tuple(x["tables"]):x["requests"] for x in replay.read(PLAN) if x["source"]==src}
    _,_,p,q = next(x for x in replay.ROLES if src in x[:2])
    work = {}
    for reader in ("a","b"):
        for tables, items in sorted(groups.items()):
            if len(tables)==len(replay.SCHEMA[src]): continue
            task = dict(reader=reader,tables=tables,items=sorted(items),checks=[])
            work[reader,tables] = task
    for seed, order in product(seeds,replay.ORDERS):
        active = [r for r in work.values() if not r["checks"] or r["checks"][-1]["code"]==0]
        if not active: break
        files = {t:replay.encode(src,t,v[0] if order=="ASC" else v[0][::-1])[0]
                 for t,v in replay.populations(src,seed).items()}
        for r in active:
            script = ("blind46/"+p if r["reader"]=="a" else "blind46b/"+q)+"/solve.py"
            result = trial(src,ROOT/"review"/script,r["tables"],[x for i,x in docs.items() if i in r["items"]],files)
            r["checks"].append(dict(seed=seed,direction=order,**result))
        print(kind,src,seed,order,len(active),sum(x["checks"][-1]["code"]==78 for x in active),flush=True)
    out = json.dumps(list(work.values()),sort_keys=True,allow_nan=False).encode()
    dest.write_bytes(gzip.compress(out,mtime=0))

if __name__=="__main__":
    replay.check_files()
    for list_name in ("rank","strict"):
        for line in (ROOT/f"masked/{list_name}.sha256").read_text().splitlines():
            h,p=line.split("  ")
            assert sha256((ROOT/p).read_bytes()).hexdigest()==h
    folder = ROOT/"results/strict"
    folder.mkdir(exist_ok=True)
    for kind,seeds in (("previous",replay.SEEDS[:2]),("fixed",SEEDS)):
        for src in sorted(replay.SCHEMA):
            dest = folder/f"{kind}-{src}.json.gz"
            if not dest.exists(): collect(kind,seeds,src,dest)
