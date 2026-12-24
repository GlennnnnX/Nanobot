"""Assemble the offline benchmark package without any external instances or model files."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import sys,subprocess
from distribution.package import OUT,WORK,package

HERE=Path(__file__).parent
NAME="TabTS-evaluator-5.0-local"
STAGE=WORK/"evaluator50"

def build():
    payload={"README.md":(HERE/"REVIEW.md").read_bytes(),
             "check.py":(HERE/"review_check.py").read_bytes(),
             "requirements.txt":b"duckdb==2.0.1\n"}
    for prefix,d,n in [("Classic400-v4.6","evaluation-4.6",3),("Classic400-v5.0","reading-5.0",3),
                     ("TabTS-coverage-5.0","policy-5.0",2)]:
        lines=(OUT/(prefix+"-SHA256SUMS")).read_text().splitlines()
        assert len(lines)==n
        for line in lines:
            h,k=line.split("  ")
            assert k.startswith(prefix)and k.endswith("-local.zip")
            data=(OUT/k).read_bytes()
            assert h==sha256(data).hexdigest()
            payload[d+"/"+k]=data
    for f in ("controller.py","access.py","access_check.py","wire_grade.py","fresh.py","rounding.py","ACCESS.md","slices.py","SLICES.md"):
        payload["tools/"+f]=(HERE/f).read_bytes()
    payload["tools/cards.jsonl"]=(WORK.parent/"results/access/cards.jsonl").read_bytes()
    payload["tools/slices.csv"]=(WORK.parent/"results/access/slices.csv").read_bytes()
    package(NAME,payload)

if __name__=="__main__":
    build()
    with ZipFile(OUT/(NAME+".zip"))as z:z.extractall(STAGE)
    subprocess.run([sys.executable,"-uB","check.py",*sys.argv[1:]],cwd=STAGE,check=True)
