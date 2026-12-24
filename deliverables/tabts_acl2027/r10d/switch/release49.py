"""Split the controller, its large proof dependency and a strictly allowlisted input pack."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
from tempfile import TemporaryDirectory
import json,subprocess,sys
from distribution.package import package,OUT,WORK
from .release48 import update
from .reproduce import ROOT,CONTROLLER,CONTROLLER_SHA
from classic.t4.update import patch
from classic.release.v49 import OLD,NEW

STAGE=WORK/"edition49"
PREFIX="TabTS-coverage-4.9-"
INTRO="""**Evaluator only. Contains answer labels. Keep this directory outside the solver environment.**
The separate inputs archive has no labels. Even that archive is a batch for study, never one evaluation message. In a run, pass only the packet object of one trial to an isolated solver with no access to the archives, logs, filenames, other requests, or this file system. This is a protocol boundary. These scripts do not create a security sandbox.

"""
PROOF=f"""The independent evidence replay also needs the separate evaluator archive named `{CONTROLLER}`, SHA-256 `{CONTROLLER_SHA}`. Put a copy in this controller's `output` directory for the replay. The archive is deliberately absent from both coverage packages. No proof dependency is needed for scoring or exporting requests.

"""
GUIDE="""# TabTS coverage inputs · 4.9

This local research copy contains only English requests with their schema, guide, constraints and two documentation fields. These are open development inputs. The 1,596 lines are stand-alone packets without ids, solutions, data or evaluator code. Do not provide the batch to a solver during an evaluation. A batch-aware reader must be reported separately.

To evaluate, an independent controller supplies one packet per fresh context and records raw replies outside the solver environment. The correct response format is an array of distinct schema table names in JSON or literal null to abstain. Do not return computed rows. Keep the batch, instructions and evaluation logs separate. Do not share externally until release permissions are resolved.
"""

def controller():
    v=update()
    prior=v.pop("output/Classic400-v4.8-selection-local.zip")
    name="output/Classic400-v4.9-selection-local.zip"
    v[name]=(ROOT/name).read_bytes()
    for k in ("README.md","switch/score.py","switch/edition.py"):
        v[k]=v[k].replace(b"4.8",b"4.9")
    patch(v,"switch/edition.py",sha256(prior).hexdigest(),sha256(v[name]).hexdigest())
    patch(v,"README.md","This is a local controller",INTRO+"This is a local controller")
    patch(v,"README.md","## Rebuilding evidence\n","## Rebuilding evidence\n\n"+PROOF.rstrip()+"\n")
    patch(v,"README.md","Each packet gets an edition-specific ticket.",
          "Each ticket is the hash of its packet. Edition 4.9 clarifies the calendar regressor in nine of these 133 requests since 4.8. It changes 108 packets.")
    assert sha256(v.pop("output/"+CONTROLLER)).hexdigest()==CONTROLLER_SHA
    with ZipFile(OUT/CONTROLLER)as z:v["inventory.csv"]=z.read("inventory.csv")
    patch(v,"switch/score.py","from zipfile import ZipFile\n","")
    patch(v,"switch/score.py",'    with ZipFile(BASE/"output/Classic400-v4.6-controller-local.zip")as z:\n        meta={r["id"]:r for r in csv.DictReader(io.StringIO(z.read("inventory.csv").decode()))}',
          '    with (BASE/"inventory.csv").open()as h:\n        meta={r["id"]:r for r in csv.DictReader(h)}')
    patch(v,"switch/score.py","import csv,io,json,re","import csv,json,re")
    return v

def build():
    name=PREFIX+"controller-local"
    v=controller()
    package(name,v)
    with ZipFile(OUT/(name+".zip"))as z:z.extractall(STAGE)
    subprocess.run([sys.executable,"-B","-m","switch.score","check"],cwd=STAGE,check=True)
    # Use a fresh temporary file. Only the packet part goes into the input archive.
    with TemporaryDirectory()as home:
        path=Path(home)/"batch.jsonl"
        subprocess.run([sys.executable,"-B","-m","switch.edition","4.9",str(path)],cwd=STAGE,check=True)
        raw=path.read_bytes()
    assert raw.count(NEW.encode())==108
    prior={json.dumps(json.loads(line)["packet"],sort_keys=True)for line in (ROOT/"review/bank48/selection/tasks.jsonl").read_text().splitlines()}
    sent=[]
    for s in raw.splitlines():
        r=json.loads(s)
        assert set(r)=={"packet","ticket"}
        p=r["packet"]
        assert set(p)=={"task","source","schema","common_rules","guide","prompt","eligibility","export_policy"}
        assert set(p["common_rules"])=={"notes","keys","foreign_keys"}
        assert all(type(v)is str for k,v in p.items()if k not in ("schema","common_rules"))
        line=json.dumps(p,separators=(",",":"))
        assert sha256(line.encode()).hexdigest()==r["ticket"]
        prior.remove(json.dumps(p,sort_keys=True).replace(NEW,OLD))
        sent.append(line)
    assert not prior
    assert len(set(sent))==len(sent)==1596
    safe=PREFIX+"inputs-local"
    package(safe,{"README.md":GUIDE.encode(),"packets.jsonl":("\n".join(sent)+"\n").encode()})
    with ZipFile(OUT/(safe+".zip"))as z:
        assert sorted(z.namelist())==["README.md","SHA256SUMS","packets.jsonl"]
    files=[OUT/(k+".zip")for k in (name,safe)]
    (OUT/(PREFIX+"SHA256SUMS")).write_text("".join(sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n"for p in files))

if __name__=="__main__":build()
