"""Only the files needed for dispatch, scoring, and the two independent proof replays."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import subprocess,sys
from distribution.package import package,OUT
from .reproduce import ROOT,MODULES,CONTROLLER

NAME="TabTS-coverage-4.7-controller-local"

def artifacts():
    paths=["switch/"+x for x in (*MODULES,"semantics.md","reproduce.py","f1hashes.csv","cards.py",
                               "reading.py","edition.py","score.py")]
    paths+=["classic/universe/run.py","output/"+CONTROLLER]
    paths+=["output/Classic400-v4."+n+"-selection-local.zip"for n in ("6","7")]
    paths+=["results/switch/"+x for x in ("certificates.jsonl","omissions.csv","omission-rates.csv",
                                          "canonical.json","canonical.jsonl","releases.csv","mixed.csv")]
    return {k:(ROOT/k).read_bytes()for k in paths}

if __name__=="__main__":
    package(NAME,dict(artifacts(),**{"README.md":(ROOT/"switch/README.md").read_bytes()}))
    with TemporaryDirectory()as tmp:
        with ZipFile(OUT/(NAME+".zip"))as z:z.extractall(tmp)
        cmd=[sys.executable,"-B","-m","switch.score","check"]
        subprocess.run(cmd,cwd=tmp,env={"HOME":tmp,"PYTHONNOUSERSITE":"1"},check=True)
