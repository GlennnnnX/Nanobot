"""Bundle small aggregate counters and checked reconstruction code only."""
from distribution.package import ROOT, package

def make():
    assets = {"README.md": (ROOT/"variants/README.md").read_bytes(),
              "replay.py": (ROOT/"variants/replay.py").read_bytes(),
              "requirements.txt": b"sqlglot==30.41.0\n"}
    for parent, names in (
        ("variants", "protocol.md protocol.sha256 implementation.md implementation.sha256 parent.md parent.sha256 completion.md completion.sha256 complete.py classify.py files.json census.py panel.py bounds.py parent.py check.py"),
        ("results/variants", "inventory.csv supports.csv deletions.csv extra.csv bounds.csv summary.csv complete.csv decisions.csv totals.csv")):
        for name in names.split():
            path = parent + "/" + name
            assets[path] = (ROOT / path).read_bytes()
    package("TabTS-readings-5.0-local", assets)

if __name__ == "__main__":
    make()
