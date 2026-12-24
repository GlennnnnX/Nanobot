"""Rebuild the two-release test using private input files and the frozen controller."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import csv,os,shutil,subprocess,sys

HERE=Path(__file__).resolve().parent

def read(path):
    with path.open()as f:return list(csv.DictReader(f))

def totals(home):
    directory=read(home/"releases.csv")
    rows=read(home/"mixed.csv")
    assert len(directory)==58 and len(rows)==3886
    groups={(x["directory"],x["mode"]) for x in directory}
    assert Counter((r["directory"],r["mode"]) for r in rows)==Counter({k:67 for k in groups})
    counts=[]
    for d in ("drivers","constructors"):
        x,=[z for z in directory if z["mode"]=="aligned" and z["directory"]==d]
        counts.append((int(x["absent_active"]),int(x["active"])))
    assert counts==[(15,120),(3,37)]
    def bymode(key):
        z=[r for r in rows if r["mode"]==key and r["extra"]=="1"]
        assert len(z)==len({r["id"] for r in z})==67
        return z
    x=bymode("aligned")
    assert all(r["stable"]==r["guard"]==r["python"]=="1" for r in x)
    changed=[r for r in x if r["disjoint"]=="1"]
    assert (len(changed),len({r["sql_group"] for r in changed}),sum(int(r["numeric"]) for r in x))==(34,31,30)
    masks=[sum(int(r["disjoint"]) for r in bymode("r"+str(j))) for j in range(7867,7891)]
    assert (min(masks),round(mean(masks),1),max(masks))==(0,19.4,40)
    print("Two-release indicators verified",counts,len(changed),len(masks),flush=True)

def rebuild(root):
    with TemporaryDirectory()as d:
        stage=Path(d)
        control=HERE/"code/output/Classic400-v4.6-controller-local.zip"
        with ZipFile(control)as z:z.extractall(stage)
        shutil.copytree(HERE/"vintage",stage/"switch")
        (stage/"results/switch").mkdir(parents=True)
        (stage/"work.nosync/switch").mkdir(parents=True)
        for x in read(HERE/"vintage/sources.csv"):
            src=root/x["mirror"]
            assert sha256(src.read_bytes()).hexdigest()==x["sha256"],x["mirror"]
            dst=stage/"inputs"/x["mirror"]
            dst.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(src,dst)
        env={k:v for k,v in os.environ.items()if k not in ("PYTHONHOME","PYTHONPATH")}
        env.update(PYTHONNOUSERSITE="1",VECLIB_MAXIMUM_THREADS="1",OPENBLAS_NUM_THREADS="1")
        subprocess.run([sys.executable,"-uB","-m","switch.vintages"],cwd=stage,env=env,check=True)
        for name in ("mixed.csv","releases.csv"):
            assert read(stage/"results/switch"/name)==read(HERE/"code/results/switch"/name),name
    print("All source-derived decisions reproduced")

if __name__=="__main__":
    if not __debug__:raise SystemExit("Use unoptimized CPython 3.11")
    p=ArgumentParser()
    p.add_argument("--inputs",type=Path)
    args=p.parse_args()
    totals(HERE/"code/results/switch")
    if args.inputs:rebuild(args.inputs)
