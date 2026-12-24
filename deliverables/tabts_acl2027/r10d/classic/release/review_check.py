"""Verify only published software and generated data. Never execute a system submission here."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json,shutil,subprocess,sys

BASE=Path(__file__).resolve().parent
FROZEN=BASE/"evaluation-4.6"
READING=BASE/"reading-5.0"
PROOF=BASE/"policy-5.0"

def manifest(path):
    hs={}
    for line in (path/"SHA256SUMS").read_text().splitlines():
        h,k=line.split("  ")
        assert k not in hs and len(h)==64 and (path/k).resolve().is_relative_to(path)
        assert sha256((path/k).read_bytes()).hexdigest()==h,k
        hs[k]=h
    return hs

def extract(path,target):
    with ZipFile(path)as z:
        assert len(set(z.namelist()))==len(z.namelist())
        assert all((target/k).resolve().is_relative_to(target)for k in z.namelist())
        z.extractall(target)
        assert set(z.namelist())==set(manifest(target))|{"SHA256SUMS"}

def run(dest,verify,full):
    assert __debug__
    manifest(BASE)
    root=dest.resolve()
    root.mkdir()
    def call(where,*args):
        subprocess.run([sys.executable,"-uB",*args],cwd=where,check=True,
                       env={"HOME":str(root),"TMPDIR":str(root),"PYTHONNOUSERSITE":"1"})
    def unpack(edition,folder):
        for role in ("selection","practice","controller"):
            extract(folder/f"Classic400-v{edition}-{role}-local.zip",root/edition/role)
    unpack("4.6",FROZEN)
    unpack("5.0",READING)
    cov=root/"coverage"
    extract(PROOF/"TabTS-coverage-5.0-controller-local.zip",cov)
    extract(PROOF/"TabTS-coverage-5.0-inputs-local.zip",root/"policy-inputs")
    legacy="Classic400-v4.6-controller-local.zip"
    shutil.copyfile(FROZEN/legacy,cov/"output"/legacy)
    for edition in ("4.6","5.0"):
        name="Classic400-v"+edition+"-selection-local.zip"
        assert (cov/"output"/name).read_bytes()==((READING if edition=="5.0"else FROZEN)/name).read_bytes()
    for e in ("4.6","5.0"):
        cut=root/e/"selection"
        assert set(manifest(cut))=={"GUIDE.md","contract.json","requests.jsonl","schema.json","README.md"}
    orig=root/"4.6/controller"
    curr=root/"5.0/controller"
    assert not (set(manifest(orig))-set(manifest(curr)))
    for k in manifest(orig):
        if k.startswith(("tables/","panels/","audit/"))or k in ("schema.json","reference.jsonl","inventory.csv"):
            assert (orig/k).read_bytes()==(curr/k).read_bytes(),k
    src=root/"policy-inputs"
    assert set(manifest(src))=={"README.md","packets.jsonl"}
    print("Cohort, labels, SQL, rows and original panels match across editions.",flush=True)
    call(cov,"-m","switch.score","check")
    call(cov,"-m","switch.edition","5.0","messages.jsonl")
    lines=(src/"packets.jsonl").read_bytes().splitlines()
    assert len(set(lines))==len(lines)==1596
    for wire,original in zip((cov/"messages.jsonl").read_bytes().splitlines(),lines,strict=True):
        packet=json.loads(original)
        assert set(packet)=={"task","source","schema","common_rules","guide","prompt","eligibility","export_policy"}
        assert json.loads(wire)==dict(ticket=sha256(original).hexdigest(),packet=packet)
    call(curr,"-m","classic.t4.routing")
    call(BASE,"tools/controller.py",str(root),"slices")
    if verify or full:
        call(BASE,"tools/controller.py",str(root),"rounding")
        call(curr,"-m","classic.t4.verify","--archives",str(READING),*(["--full"]if full else []))
        call(orig,"-m","classic.t4.verify","--archives",str(FROZEN))
    if full:call(cov,"switch/reproduce.py")
    print("Verified",("full"if full else "short"if verify else "interfaces"),flush=True)

if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,help="extract into this new directory and keep controller files")
    p.add_argument("--verify",action="store_true",help="also run both short SQL suites")
    p.add_argument("--full",action="store_true",help="also regenerate all 78 core panels and replay policy proofs")
    a=p.parse_args()
    if not __debug__ or sys.version_info[:2]!=(3,11):p.error("use unoptimized CPython 3.11")
    if a.out:run(a.out,a.verify,a.full)
    else:
        with TemporaryDirectory()as t:run(Path(t)/"test",a.verify,a.full)
