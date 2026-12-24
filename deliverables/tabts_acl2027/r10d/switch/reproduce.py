"""One-command fresh replay. No existing generator cache or caller PYTHONPATH is used."""
from argparse import ArgumentParser
from hashlib import sha256,file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import csv,os,shutil,subprocess,sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
CONTROLLER="Classic400-v4.6-controller-local.zip"
CONTROLLER_SHA="8cc4185e8dda21e17942c849fbd75312aa3d4759e194d7d81a23a2ef5afc38cf"
MODULES=("domain.py","protocol.md","protocol.sha256","verify.py","certificate.py","canonical.py",
         "archive.md","archive.sha256","vintages.py")

def copy(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(src,dst)

def prepare(root):
    archive=ROOT/"output"/CONTROLLER
    assert sha256(archive.read_bytes()).hexdigest()==CONTROLLER_SHA
    destination=root/"work.nosync/classic46/controller"
    with ZipFile(archive)as z:z.extractall(destination)
    for f in MODULES:copy(HERE/f,root/"switch"/f)
    copy(ROOT/"classic/universe/run.py",root/"classic/universe/run.py")
    (root/"results/switch").mkdir(parents=True)
    (root/"work.nosync/switch").mkdir()
    return destination

def archives(root,parquet,bird):
    copy(bird,root/"work.nosync/bird/formula_1.sqlite")
    copy(HERE/"f1hashes.csv",root.parent/"results/replay_inputs.csv")
    for r in csv.DictReader((HERE/"f1hashes.csv").read_text().splitlines()):
        name=Path(r["mirror"]).name
        src=parquet/name
        with src.open("rb")as f:assert file_digest(f,"sha256").hexdigest()==r["sha256"]
        copy(src,root.parents[1]/"data_v2.nosync/raw"/r["mirror"])

def run(parquet=None,bird=None):
    with TemporaryDirectory()as tmp:
        root=Path(tmp)/"study/benchmark"
        ctl=prepare(root)
        env={"HOME":tmp,"TMPDIR":tmp,"LC_ALL":"C","PYTHONNOUSERSITE":"1",
             "PYTHONPATH":os.pathsep.join(map(str,(ctl,root/"classic/universe",root/"switch")))}
        def execute(module):
            subprocess.run([sys.executable,"-PuB",str(root/"switch"/(module+".py"))],env=env,cwd=root,check=True)
        def compare(k):
            f="results/switch/"+k
            payload=(root/f).read_bytes()
            assert payload==(ROOT/f).read_bytes(),k
            print("exact",sha256(payload).hexdigest(),k,flush=True)
        if not parquet:
            execute("verify")
            execute("certificate")
            for f in ("certificates.jsonl","omissions.csv","omission-rates.csv"):compare(f)
            execute("canonical")
            for f in ("canonical.json","canonical.jsonl"):compare(f)
        else:
            archives(root,parquet,bird)
            execute("vintages")
            for f in ("releases.csv","mixed.csv"):compare(f)

if __name__=="__main__":
    if not __debug__ or sys.version_info[:2]!=(3,11):raise SystemExit("Use unoptimized CPython 3.11")
    p=ArgumentParser(description=__doc__)
    p.add_argument("--racing",type=Path,help="folder containing the five RelBench Parquet files")
    p.add_argument("--bird",type=Path,help="path of the earlier formula_1.sqlite database")
    a=p.parse_args()
    if bool(a.racing)!=bool(a.bird):p.error("Provide both racing sources or neither")
    run(a.racing,a.bird)
