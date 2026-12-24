"""Produce coverage controller and answer-free development packets for the candidate reading."""
from hashlib import sha256
from tempfile import TemporaryDirectory
from pathlib import Path
from zipfile import ZipFile
import json,subprocess,sys
from classic.t4.update import data,patch
from distribution.package import package,OUT,WORK

PREFIX="TabTS-coverage-5.0-"
STAGE=WORK/"edition50"

def upgrade():
    v=data("TabTS-coverage-4.9-controller-local")
    old=v.pop("output/Classic400-v4.9-selection-local.zip")
    src="output/Classic400-v5.0-selection-local.zip"
    x=v[src]=(OUT/Path(src).name).read_bytes()
    patch(v,"switch/edition.py",sha256(old).hexdigest(),sha256(x).hexdigest())
    patch(v,"README.md","Edition 4.9 clarifies the calendar regressor in nine of these 133 requests since 4.8. It changes 108 packets.",
          "The 5.0 guide clarifies weighting and eligibility. Four retail requests also spell out the historical mean. Earlier collection logs have their own edition. Use each only with its matching scorer.")
    for k in ("README.md","switch/score.py","switch/edition.py"):
        v[k]=v[k].replace(b"4.9",b"5.0")
    return v

def main():
    name=PREFIX+"controller-local"
    package(name,upgrade())
    with ZipFile(OUT/(name+".zip"))as z:z.extractall(STAGE)
    subprocess.run([sys.executable,"-B","-m","switch.score","check"],cwd=STAGE,check=True)
    prior=data("TabTS-coverage-4.9-inputs-local")
    with TemporaryDirectory()as home:
        path=Path(home)/"batch.jsonl"
        subprocess.run([sys.executable,"-B","-m","switch.edition","5.0",str(path)],cwd=STAGE,check=True)
        raw=path.read_bytes()
    with ZipFile(OUT/"Classic400-v5.0-selection-local.zip")as z:
        text=z.read("GUIDE.md").decode().rstrip()
        prompts={q["prompt"]for q in map(json.loads,z.read("requests.jsonl").splitlines())}
    lines=[]
    for s in raw.splitlines():
        r=json.loads(s)
        p=r["packet"]
        assert set(r)=={"packet","ticket"}and p["prompt"]in prompts and p["guide"]==text
        assert set(p)=={"task","source","schema","common_rules","guide","prompt","eligibility","export_policy"}
        assert set(p["common_rules"])=={"notes","keys","foreign_keys"}
        assert all(type(v)is str for k,v in p.items()if k not in ("schema","common_rules"))
        line=json.dumps(p,separators=(",",":"))
        assert sha256(line.encode()).hexdigest()==r["ticket"]
        lines.append(line)
    assert len(set(lines))==len(lines)==1596 and set(lines).isdisjoint(prior["packets.jsonl"].decode().splitlines())
    inputs=PREFIX+"inputs-local"
    package(inputs,{"README.md":prior["README.md"].replace(b"4.9",b"5.0"),
                    "packets.jsonl":("\n".join(lines)+"\n").encode()})
    files=[OUT/(k+".zip")for k in (name,inputs)]
    (OUT/(PREFIX+"SHA256SUMS")).write_text("".join(sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n"for p in files))

if __name__=="__main__":main()
