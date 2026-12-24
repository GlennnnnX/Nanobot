"""A separate row-free study of reports authored outside this project."""
from distribution.package import ROOT,package
from rdl.replay import DERIVED,RAW

def make():
    assets={"README.md":(ROOT/"rdl/README.md").read_bytes(),
            "replay.py":(ROOT/"rdl/replay.py").read_bytes(),
            "requirements.txt":b"duckdb==2.0.1\nsqlglot==30.41.0\n"}
    for folder,files in (
        ("rdl","protocol.md protocol.sha256 execution.md execution.sha256 rotation.md rotation.sha256 scoring.md scoring.sha256 embed.sha256 source.py panel.py rotation.py base.py embed.py features.py evidence.py measures.py".split()),
        ("triage","design.py encode.py weights.sha256.txt download.py interval.py".split()),
        ("results/rdl",RAW+DERIVED+["features.csv"])):
        for name in files:
            path=folder+"/"+name
            assets[path]=(ROOT/path).read_bytes()
    package("TabTS-reports-5.0-local",assets)
if __name__=="__main__":make()
