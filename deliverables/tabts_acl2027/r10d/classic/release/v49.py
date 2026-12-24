"""Disambiguate the time regressor. Publish new wordings alongside immutable evaluations."""
from hashlib import sha256
from statistics import fmean
from zipfile import ZipFile
import json,subprocess,sys
from distribution.package import package,WORK,OUT
from ..t4.questions import parse
from ..t4.update import data,patch

STAGE=WORK/"classic49"
PREFIX="Classic400-v4.9-"
OLD="Fit ordinary least squares with month index zero at "
NEW="Fit ordinary least squares against elapsed calendar months, preserving gaps, with month index zero at "
TESTS="""    # The four observed means are 0,1,2,3 in all cases. Compacting the labels always gives slope 1.
    for months,slope in [((1,2,3,4),1),((1,3,4,5),0.7429),((1,2,4,5),0.7),((1,2,3,5),0.7429)]:
        yield "q013",str(months),plant(dict(zip(months,range(4)))),[dict(segment="Mill",slope=slope,month_n=4)]
"""
NOTE="""## Reading edition 4.9

The 21 trend-slope requests now specify elapsed calendar months even when a month is missing. The sole change in the task text is recorded in audit/calendar.json. The reference answers, programs, scorer, table lists and panels remain fixed. Four constructed regressions check a calendar with no gap and one with each possible interior gap. With values 0, 1, 2, 3 at indices 0, 2, 3, 4, the sum of cross products about the means is 6.5 and the sum of squared time deviations is 8.75. Report 0.7429. Compressing the observed months gives 1.0000.

When using this release to reproduce an earlier evaluation, always provide the wording recorded for the run. See the release record below. Never assign responses collected with another wording to edition 4.9."""

def revise(role,manifest):
    v=data("Classic400-v4.8-"+role+"-local")
    before=list(map(json.loads,v["requests.jsonl"].splitlines()))
    assert v["requests.jsonl"].count(OLD.encode())==21
    v["requests.jsonl"]=v["requests.jsonl"].replace(OLD.encode(),NEW.encode())
    after=list(map(json.loads,v["requests.jsonl"].splitlines()))
    changed=[]
    for q,r in zip(before,after,strict=True):
        if q["id"].startswith("c"):assert q==r
        else:
            assert parse(q)==parse(r)
            assert (q!=r)==(parse(r).op=="trend_slope")
        if q!=r:changed.append(q["id"])
    assert len(changed)==21 and len(set(r["prompt"]for r in after))==400
    if role!="controller":
        patch(v,"README.md","Reading edition 4.8.","Reading edition 4.9.")
        return v
    print("changed",len(changed),"mean words",fmean(len(q["prompt"].split())for q in after))
    v["audit/calendar.json"]=(json.dumps(dict(ids=changed,old=OLD,new=NEW),indent=2)+"\n").encode()
    v["archives.json"]=(json.dumps(manifest,indent=2)+"\n").encode()
    patch(v,"README.md","local controller v4.8","local controller v4.9")
    patch(v,"README.md","## Reading edition 4.8",NOTE+"\n\n## Earlier changes in 4.8")
    patch(v,"README.md","## Evaluation in v4.8","## Evaluation in v4.9")
    for p in ("README.md","classic/t4/verify.py"):
        patch(v,p,"120 constructed checks","124 constructed checks")
    patch(v,"classic/t4/verify.py","list(report_edges.validate()))==22","list(report_edges.validate()))==26")
    patch(v,"classic/t4/report_edges.py","def fixtures():\n","def fixtures():\n"+TESTS)
    return v

def build():
    manifest=[]
    for role in ("selection","practice","controller"):
        name=PREFIX+role+"-local"
        v=revise(role,manifest)
        if role=="controller":
            for k,x in data("Classic400-v4.6-controller-local").items():
                if k.startswith(("tables/","panels/","audit/"))or k in ("inventory.csv","reference.jsonl","row-schema.json","schema.json"):
                    assert v[k]==x,k
        package(name,v)
        path=OUT/(name+".zip")
        with ZipFile(path)as z:z.extractall(STAGE/role)
        manifest.append(dict(name=path.name,purpose=role,sha256=sha256(path.read_bytes()).hexdigest()))
    (OUT/(PREFIX+"SHA256SUMS")).write_text("".join(v["sha256"]+"  "+v["name"]+"\n"for v in manifest))
    subprocess.run([sys.executable,"-uB","-m","classic.t4.verify","--archives",str(OUT),
                   *(["--full"]if "--full"in sys.argv else [])],cwd=STAGE/"controller",check=True)

if __name__=="__main__":build()
