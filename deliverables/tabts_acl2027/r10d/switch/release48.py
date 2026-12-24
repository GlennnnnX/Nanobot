"""Issue the reading update while retaining the frozen 4.6 evaluation and its exact proofs."""
from hashlib import sha256
from zipfile import ZipFile
from tempfile import TemporaryDirectory
import subprocess,sys
from distribution.package import package,OUT
from .package import artifacts
from .reproduce import ROOT

NAME="TabTS-coverage-4.8-controller-local"

def update():
    files=artifacts()
    files["README.md"]=(ROOT/"switch/README.md").read_bytes()
    marker=sha256(files.pop("output/Classic400-v4.7-selection-local.zip")).hexdigest()
    src="output/Classic400-v4.8-selection-local.zip"
    files[src]=(ROOT/src).read_bytes()
    for k in ("README.md","switch/edition.py","switch/score.py"):
        assert b"4.7"in files[k]
        files[k]=files[k].replace(b"4.7",b"4.8")
    assert files["switch/edition.py"].count(marker.encode())==1
    files["switch/edition.py"]=files["switch/edition.py"].replace(marker.encode(),sha256(files[src]).hexdigest().encode())
    files["README.md"]=files["README.md"].replace(b"and clarifies eligibility counts.",
        b"and clarifies eligibility counts, retained imputation targets and minimum histories.")
    return files

if __name__=="__main__":
    package(NAME,update())
    with TemporaryDirectory()as tmp:
        with ZipFile(OUT/(NAME+".zip"))as z:z.extractall(tmp)
        subprocess.run([sys.executable,"-B","-m","switch.score","check"],cwd=tmp,
                       env={"HOME":tmp,"PYTHONNOUSERSITE":"1"},check=True)
