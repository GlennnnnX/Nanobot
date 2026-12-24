"""Assemble an isolated rerun on the fourth-edition files, preserving all earlier results."""
import csv
from pathlib import Path
from shutil import copyfile
from zipfile import ZipFile

SRC=Path(__file__).resolve().parent
ROOT=SRC.parent
DEST=ROOT/"work.nosync/triage/current"
OUT=ROOT/"results/selector"

def design():
    raw=(SRC/"design.py").read_text()
    raw=raw.replace('ROOT/"work.nosync/triage/original"','ROOT/"features"')
    block=raw[raw.index('    with ZipFile'):raw.index('    neural={}')]
    raw=raw.replace(block,'''    q=list(map(json.loads,(ROOT/"requests.jsonl").read_text().splitlines()))
    schema=json.loads((ROOT/"schema.json").read_text())
    fk=json.loads((ROOT/"contract.json").read_text())["foreign_keys"]
''')
    index=raw.index('    with ZipFile')
    raw=raw[:index]+'''    with (ROOT/"inventory.csv").open()as f:
        rows={v["id"]:v for v in csv.DictReader(f)}
    pairs=defaultdict(set)
    for x in map(json.loads,(ROOT/"audit/witnesses.jsonl").read_text().splitlines()):
        pairs[x["id"]].add(x["axis"])
    meta={r["id"]:r for r in map(json.loads,(ROOT/"audit/reductions.jsonl").read_text().splitlines())}
    with (ROOT/"triage/declarations.csv").open()as f:
'''+raw[raw.index('        old='):].replace('    for line in Path("triage/before.sha256").read_text().splitlines():','    for line in Path("triage/manifest.txt").read_text().splitlines():')
    return raw.replace('    sets=inputs(FOLDER)','    OUT.mkdir(parents=True,exist_ok=True)\n    sets=inputs(FOLDER)')

def setup(current=False):
    path=f"Classic400-v4.{current}-controller-local.zip"if current else "Classic400-v4-evaluator-local.zip"
    with ZipFile(ROOT/"output"/path)as z:
        z.extractall(DEST)
    folder=DEST/"triage"
    folder.mkdir(exist_ok=True)
    for name in ("predict","evaluate","folds","follow","encode","download"):
        copyfile(SRC/(name+".py"),folder/(name+".py"))
    for name in ("weights.sha256.txt","protocol.md","followup.md"):
        copyfile(SRC/name,folder/name)
    (folder/"design.py").write_text(design())
    with (ROOT/"results/necessity/classic2-metadata.csv").open()as f,(folder/"declarations.csv").open("w")as h:
        w=csv.writer(h,lineterminator="\n")
        w.writerow(["id","given"])
        w.writerows((r["id"],r["given"])for r in csv.DictReader(f))
    (DEST/"features").mkdir(exist_ok=True)
    for key in ("bge","e5","cross"):
        v=f"v4{current}"if current else "v42"
        copyfile(ROOT/"work.nosync/triage"/v/(key+".npz"),DEST/("features/"+key+".npz"))
    from hashlib import sha256
    paths=[DEST/n for n in ("requests.jsonl","contract.json","schema.json","inventory.csv","audit/reductions.jsonl",
                            "audit/witnesses.jsonl","triage/declarations.csv")]
    (folder/"manifest.txt").write_text("".join(sha256(f.read_bytes()).hexdigest()+"  "+str(f.relative_to(DEST))+"\n"for f in paths))

def archive():
    base=DEST/"results/triage"
    for p in base.rglob("*.csv"):
        target=OUT/p.relative_to(base)
        target.parent.mkdir(exist_ok=True,parents=True)
        copyfile(p,target)

if __name__=="__main__":
    import sys
    current=6 if "--v46"in sys.argv else 5 if "--current"in sys.argv else 0
    if current==6:
        DEST=ROOT/"work.nosync/triage/graded"
        OUT=ROOT/"results/graded"
    if current==5:
        DEST=ROOT/"work.nosync/triage/confirmed"
        OUT=ROOT/"results/selection"
    if "--archive"in sys.argv:
        archive()
    else:
        setup(current)
