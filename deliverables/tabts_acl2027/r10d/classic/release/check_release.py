"""Offline integrity check. No system responses are run as code."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from zipfile import ZipFile,ZIP_DEFLATED
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess,sys

BASE=Path(__file__).resolve().parent
def check(manifest):
    path=BASE/manifest
    if not path.is_file():raise SystemExit(f"Missing {manifest}. Extract both archives to the same directory.")
    seen=set()
    for line in path.read_text().splitlines():
        h,k=line.split("  ",1)
        item=(path.parent/k).resolve()
        assert item.is_relative_to(BASE)and item not in seen and item.is_file(),k
        assert sha256(item.read_bytes()).hexdigest()==h,k
        seen.add(item)
    return seen

def participant(target):
    names={"core.jsonl","policy.jsonl","system.json","wire.py","README.md","SHA256SUMS"}
    src=BASE/"inputs"
    assert sha256((src/"SHA256SUMS").read_bytes()).hexdigest()=="7b4383ba967c9790b73ee9f41c46ca09730634f80b7fc580557c118a809e6043"
    assert check("inputs/SHA256SUMS")=={src/k for k in names-{"SHA256SUMS"}}
    for key,n,fields in (("core",400,{"contract"}),("policy",1596,{"common_rules","eligibility","export_policy"})):
        lines=(src/(key+".jsonl")).read_bytes().splitlines()
        assert len(set(lines))==len(lines)==n
        assert all(set(json.loads(v))==fields|{"task","source","schema","guide","prompt"} for v in lines)
    with ZipFile(target,"x",compression=ZIP_DEFLATED)as z:
        for name in sorted(names):z.writestr(name,(src/name).read_bytes())
    with ZipFile(target)as z:
        assert set(z.namelist())==names and z.testzip() is None
    print("Separate input-only participant kit",target)

if __name__=="__main__":
    if not __debug__ or sys.version_info[:2]!=(3,11):raise SystemExit("Use unoptimized CPython 3.11")
    parser=ArgumentParser()
    parser.add_argument("--participant",type=Path,help="Write only the public selection inputs to a new ZIP")
    args=parser.parse_args()
    if args.participant:
        participant(args.participant)
        sys.exit(0)
    s=check("SOFTWARE.sha256")
    d=check("DATA.sha256")
    assert not s&d
    for folder in ("inputs","evaluator","study","original","external","readings","reports"):
        assert check(folder+"/SHA256SUMS")<=s|d
    print("Software and data verified",len(s),len(d),flush=True)
    with TemporaryDirectory()as tmp:
        subprocess.run([sys.executable,"-B","check.py","--out",str(Path(tmp)/"scratch")],
                       cwd=BASE/"evaluator",check=True)
    print("Interfaces verified. Additional checks and scoring commands are in START.md.")
