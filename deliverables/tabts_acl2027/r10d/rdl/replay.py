"""Default mode uses only the bundled summaries and Python standard library."""
from argparse import ArgumentParser
from hashlib import sha256
from itertools import combinations,product
from triage.interval import gap,extremes
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import sys
from rdl import evidence,measures,source

HERE=Path(__file__).resolve().parent
RESULTS=HERE/"results/rdl"
RAW=[f"{d}-{part}.csv" for d in source.DOMAINS for part in ("edges","panel","rotate","keys")]+["base.csv"]
DERIVED="evidence.csv lower.csv status.csv methods.csv contrasts.csv named.csv".split()

def integrity():
    for m in (HERE/"SHA256SUMS",*sorted((HERE/"rdl").glob("*.sha256"))):
        for line in m.read_text().splitlines():
            h,k=line.split("  ",1)
            item=(HERE/k).resolve()
            assert item.is_relative_to(HERE) and sha256(item.read_bytes()).hexdigest()==h,k

def compare(temp,files):
    for name in files:
        assert (temp/name).read_bytes()==(RESULTS/name).read_bytes(),name

def audit_bounds(labels,by_id):
    # Compare the sort-based algorithm to explicit worst cases, even when sizes differ.
    def exhaustive(pairs,lo,hi):
        all_gaps=[gap(pairs,x) for x in measures.completions(lo,hi)]
        assert extremes(pairs,lo,hi)==(min(all_gaps),max(all_gaps))
    choices=list(measures.completions(set(),{"a","b","c"}))
    for a,b in product(choices,repeat=2):
        for lo in choices:
            exhaustive([(a,b),(set(),{"b","c"})],lo,choices[-1])
            exhaustive([(a,b)],lo,choices[-1])
    for r in labels:
        predictions=by_id[r["id"]]
        for x,y in list(combinations(measures.PLAIN,2))+list(zip(measures.RICH,measures.PLAIN)):
            pairs=[(set(a[:3]),set(b[:3])) for a,b in zip(predictions[x],predictions[y],strict=True)]
            for column in measures.POLICIES:
                exhaustive(pairs,set(r[column].split()),set(r["named"].split()))

def check(temp):
    # Independent consistency checks on released labels and fixed retrieval decisions.
    labels=source.read(temp/"lower.csv")
    detail=source.read(temp/"named.csv")
    assert len(detail)==404*6*8
    basis={r["id"]:r for r in labels}
    assert set(basis)=={r["id"] for r in source.read(temp/"base.csv")}
    by_id=measures.rankings(temp)
    audit_bounds(labels,by_id)
    for x in detail:
        r=basis[x["id"]]
        expected=set(r["named"].split())
        k=len(expected) if x["b"] in ("named","oracle") else int(x["b"])
        found=[set(order[:k]) for order in by_id[x["id"]][x["method"]]]
        counts=[len(expected.intersection(y)) for y in found]
        assert sum(c==len(expected) for c in counts)==4*float(x["mean_cover"])
        assert int(min(counts)==len(expected))==int(x["all_cover"])
        assert abs(sum(2*c/(len(expected)+len(y)) for c,y in zip(counts,found))-4*float(x["mean_f1"]))<1e-10
        if x["method"]=="hash":assert x["mixed"]=="0" and x["fixed_set"]=="1"
    for r in source.read(temp/"contrasts.csv"):
        assert -1<=float(r["low"])<=float(r["named"])<=float(r["high"])<=1

def verify(archive):
    integrity()
    with TemporaryDirectory() as directory:
        temp=Path(directory)
        if archive:
            from rdl import panel,rotation,base
            workspace=temp/"work"
            source.inventory(archive,workspace)
            panel.run(archive,workspace,temp)
            rotation.run(archive,workspace,temp)
            base.run(archive,workspace,temp)
            compare(temp,RAW)
        else:
            for name in RAW:shutil.copyfile(RESULTS/name,temp/name)
        shutil.copyfile(RESULTS/"features.csv",temp/"features.csv")
        evidence.panels(temp)
        measures.run(temp)
        compare(temp,DERIVED)
        check(temp)
    print("RDL-Bench summaries verified", "including upstream replay" if archive else "from supplied indicators")

if __name__=="__main__":
    if not __debug__ or sys.version_info[:2]!=(3,11):raise SystemExit("Use unoptimized CPython 3.11")
    p=ArgumentParser()
    p.add_argument("--archive",type=Path)
    verify(p.parse_args().archive)
