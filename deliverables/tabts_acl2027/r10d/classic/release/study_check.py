"""Offline rescore. Run from the extracted study folder with unoptimized Python."""
from hashlib import sha256
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import csv,json,os,subprocess,sys,shutil

HERE=Path(__file__).resolve().parent
def run(root,*args):
    env={k:v for k,v in os.environ.items()if k not in ("PYTHONPATH","PYTHONHOME")}
    env.update(OPENBLAS_NUM_THREADS="1",VECLIB_MAXIMUM_THREADS="1",PYTHONNOUSERSITE="1")
    subprocess.run([sys.executable,"-uB",*args],cwd=root,env=env,check=True)

def compare(a,b):
    if a==b:return True
    try:return isclose(float(a),float(b),abs_tol=1e-10,rel_tol=1e-10)
    except ValueError:return False

def match(root,name,drop=False):
    def rows(path):
        with path.open()as f:
            return [r for r in csv.DictReader(f)if not(drop and r["method"].startswith("batch-"))]
    expected=rows(HERE/"expected/results"/name)
    actual=rows(root/"results"/name)
    assert len(expected)==len(actual)>0,(name,len(expected),len(actual))
    for i,(x,y)in enumerate(zip(actual,expected)):
        assert x.keys()==y.keys()
        for k,v in y.items():
            assert compare(x[k],v),(name,i,k,x[k],v)
    print(name,len(actual),"rows reproduced")

LOG="""
from triage.instruction import sessions
import json
data=[dict(id=i,raw=r["submitted"])for j,r in sessions()for i in j["positions"]]
assert len({r["id"]for r in data})==len(data)==400
with open("selection.jsonl","x")as f:
    for r in data:print(json.dumps(r),file=f)
"""
def update(root):
    # The editions use the same code, splits and labels. Only the inputs and features differ.
    base=root/"work.nosync/triage"
    new=base/"revision50"
    old=base/"graded"
    with ZipFile(root/"output/Classic400-v5.0-controller-local.zip")as z:z.extractall(new)
    assert (root/"inventory.csv").read_bytes()==(new/"inventory.csv").read_bytes()
    shutil.copytree(root/"v50",new/"features")
    shutil.copytree(root/"v50",base/"v50")
    for panel in (root/"supp_features").iterdir():shutil.copytree(panel,base/panel.name)
    (new/"triage").mkdir()
    for n in ("design.py","predict.py","declarations.csv"):
        shutil.copyfile(root/"triage"/n,new/"triage"/n)
    shutil.copyfile(root/"triage/manifest50.txt",new/"triage/manifest.txt")
    run(new,"-m","triage.design")
    run(new,"-m","triage.predict")
    shutil.copytree(root/"results/triage",old/"results/triage")
    shutil.copyfile(root/"requests.jsonl",old/"requests.jsonl")
    for src,folder in ((old,"graded"),(new,"reading50")):
        where=root/"results"/folder
        where.mkdir(exist_ok=True)
        shutil.copyfile(src/"results/triage/predictions.csv",where/"predictions.csv")
    run(root,"-m","triage.stability")
    match(root,"reading50/paired.csv")
    run(root,"-m","triage.table50")
    match(root,"reading50/table.csv")
    match(root,"reading50/intervals.csv")
    run(root,"-m","triage.labels")
    match(root,"reading50/maximizers.csv")
    run(root,"-m","triage.plans")
    match(root,"reading50/plans.csv")
    match(root,"reading50/references.csv")
    match(root,"reading50/concordance.csv")
    run(root,"-m","masked.rank_checks")
    run(root,"-m","triage.missing")
    for name in ("comparisons","bounds"):match(root,"missing/"+name+".csv")
    run(root,"-m","masked.rank_metrics")
    run(root,"-m","masked.stability")
    run(root,"-m","masked.account")
    run(root,"-m","masked.strict")
    for name in ("selection","systems","strict","stability","oracle","attribution"):match(root,"ranking/"+name+".csv")
    run(root,"-m","nativejoins.mention_score","results/nativejoins","results/cross_catalog/features.csv",
        "results/mentions","results/mentions")
    for name in ("membership","pairs","rates","contrasts"):match(root,"mentions/"+name+".csv")
    run(root,"-m","triage.cross_catalog")
    for name in ("proposals","summary"):match(root,"cross_catalog/"+name+".csv")
    run(root,"-m","triage.notice")
    for name in ("notice","notice-items"):match(root,"cross_catalog/"+name+".csv")
    run(root,"-m","triage.graph")
    for name in ("proposals","pairs","summary"):match(root,"graph/"+name+".csv")
    run(root,"-m","triage.partition")
    match(root,"partition/means.csv")
    if "--full" in sys.argv:
        run(root,"-m","triage.unseen")
        for name in ("support","means"):match(root,"unseen/"+name+".csv")
    for sub,module in (("readers","triage.readers"),("focus","focus.score"),("single","focus.matched"),("scoped","triage.scope_score")):
        if not (HERE/"expected/results"/sub).is_dir():continue
        # Reused policy probes for Qwen are in the original position archive.
        # catalog_score checks the newly computed glossary comparison from dense.
        for batch in sorted((HERE/"expected/results"/sub).iterdir(),key=lambda p:(p.name=="catalog",p.name)):
            if sub=="focus"and batch.name in ("dense","catalog"):
                run(root,"-m","focus.embedded"if batch.name=="dense"else "focus.catalog_score")
            else:run(root,"-m",module,batch.name)
            if sub=="readers" and batch.name in ("qwen50","phi50"):
                run(root,"-m","triage.decompose",batch.name)
            if sub=="focus"and batch.name=="control":run(root,"-m","focus.collision")
            for f in sorted(batch.rglob("*.csv")):
                match(root,str(f.relative_to(HERE/"expected/results")))

def build(root):
    shutil.copytree(HERE/"code",root)
    with ZipFile(root/"output/Classic400-v4.6-controller-local.zip")as z:
        z.extractall(root)
        for n in ("requests.jsonl","reference.jsonl","audit/reductions.jsonl","inventory.csv"):
            z.extract(n,root/"work.nosync/classic46/controller")
    run(root,"readers.py")
    run(root,"-c",LOG)
    run(root,"-m","triage.design")
    run(root,"-m","triage.predict")
    run(root,"-m","triage.utility","selection.jsonl")
    shutil.copytree(root/"results/triage/utility",root/"results/graded/utility")
    run(root,"-m","masked.score")
    run(root,"-m","masked.audit")
    for f in ("means","contrasts","breakdown","batches"):
        match(root,"masked/"+f+".csv")
    run(root,"-m","review.challenge50.score")
    match(root,"challenge50/cases.csv")
    if (root/"review/reading68/responses.sha256").is_file():
        run(root,"-m","review.reading68.grade")
        run(root,"-m","focus.requirements")
        for name in ("items","means","pairs","fields","alternatives"):
            match(root,"reading68/"+name+".csv")
    run(root,"-m","triage.contrasts")
    for name in ("utility/means","utility/delta","contrast/results"):
        match(root,"graded/"+name+".csv")
    run(root,"-m","switch.metric")
    for name in ("comparisons","free","probe-summary"):
        match(root,"switch/"+name+".csv",True if name=="comparisons"else False)
    if (root/"switch/position_score.py").exists():
        run(root,"-m","switch.position_score")
        for name in ("position-rates","position-jobs"):
            match(root,"switch/"+name+".csv")
    update(root)

if __name__=="__main__":
    if not __debug__ or sys.version_info[:2]!=(3,11):raise SystemExit("Use unoptimized CPython 3.11")
    if sys.argv[1:] not in ([],["--full"]):raise SystemExit("usage: replay.py [--full]")
    for line in (HERE/"SHA256SUMS").read_text().splitlines():
        want,k=line.split("  ",1)
        assert sha256((HERE/k).read_bytes()).hexdigest()==want,k
    with TemporaryDirectory()as work:
        build(Path(work)/"replay")
    run(HERE,"external.py")
    run(HERE,"mixed.py")
    print("Study replay passed.")
