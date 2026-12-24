"""Verify archived summaries offline or regenerate all screens from two pinned inputs."""
from hashlib import sha256
from pathlib import Path
import os,sys

BASE=Path(__file__).resolve().parent

def main():
    if not __debug__ or sys.version_info[:2]!=(3,11):
        raise SystemExit("Use CPython 3.11 without -O.")
    bird=len(sys.argv)==3 and sys.argv[1]=="--bird"
    if len(sys.argv)>2 and not bird:raise SystemExit("python -B validate.py [[--bird] /path/to/sources]")
    for line in (BASE/"SHA256SUMS").read_text().splitlines():
        digest,k=line.split("  ")
        assert sha256((BASE/k).read_bytes()).hexdigest()==digest,k
    rebuild=len(sys.argv)==2
    os.environ["TABTS_SOURCES"]=str(Path(sys.argv[-1]).resolve(strict=True)if rebuild or bird else BASE)
    os.environ["TABTS_NATIVE_OUTPUT"]=str(BASE/("bird-rebuild"if bird else"regenerated"if rebuild else"replay"))
    from nativejoins import check,star,followup,one,report,tests,reading,meaning
    stage=check.OUT
    stage.mkdir(exist_ok=True)
    from nativejoins import calendar,caldemo,calsum,paired
    caldemo.test()
    if bird:
        calendar.run()
        paired.run()
        calsum.run()
        for p in sorted((BASE/"indicators").glob("calendar-*.csv")):
            assert fingerprint(p)==fingerprint(stage/p.name),p.name
            print(p.name,"verified from BIRD sources")
        return
    tests.main()
    if rebuild:
        for task in (check,star,followup,one):task.main()
        reading.verify_inputs()
        from nativejoins import catalog
        catalog.make()
    else:
        for p in (BASE/"indicators").glob("*.csv"):
            if not p.name.startswith("calendar-")and p.name not in ("counts.csv","sensitivity.csv","review.csv","review-means.csv","decisions.csv"):(stage/p.name).write_bytes(p.read_bytes())
    for p in (BASE/"indicators").glob("calendar-*.csv"):
        if p.name not in ("calendar-summary.csv","calendar-intersections.csv"):
            (stage/p.name).write_bytes(p.read_bytes())
    calsum.run()
    report.main()
    reading.score()
    if rebuild:meaning.main()
    for p in sorted((BASE/"indicators").glob("*.csv")):
        assert fingerprint(p)==fingerprint(stage/p.name),p.name
        print(p.name,"verified")
    print("Spider source and BIRD summary checks passed."if rebuild else"Offline summary checks passed. Input archives were not used.")
