"""Prepare the consolidated reading release. Keep every measurement on its collected edition."""
from hashlib import sha256
from statistics import fmean
from zipfile import ZipFile
import json,subprocess,sys
from distribution.package import package,WORK,OUT
from ..t4.questions import parse
from ..t4.update import data,patch

STAGE=WORK/"classic50"
PREFIX="Classic400-v5.0-"
OLD="a historical-training-mean forecast"
NEW="the unweighted arithmetic mean of the retained pre-validation monthly values"
GUIDE="""Weighting and eligibility

* Within a period, average the named analysis records with equal weight unless the request specifies an entity average. For a cohort, omit groups with no eligible entity. Group by the displayed segment text. Identical label strings form one segment. For a change in event rates, count only records with known event status for both the period minimum and the reported counts.
* Within a group, use the retained monthly series for statistics across months. Weight each retained month equally in fits, quantiles, validation losses and averages of monthly values. All ordinary least-squares fits include an intercept. The historical mean is a constant fitted before validation. Its value is independent of how many records contribute to each retained month. MAE is mean absolute prediction error.
* A forecast must have a retained target and all required reference months. For imputation and forecast evaluation, actual is the held-out monthly value. An error used to rank discrepancies is the absolute difference between actual and the estimate. Keep signed changes when ranking by their magnitude. Coverage ratios, event rates and R squared are fractions.
* For lags, round to six places using the same decimal conversion and half-tie convention as for display. Report the signed value rounded again to four places. A tie for the greatest value includes every tying group only where the request asks for all ties."""
TESTS="""    # Jan--Jun have equal monthly weight. Tripling the number of eligible days in February
    # moves the pooled record mean to 3.75 but leaves the monthly candidate at 10/6.
    values={m:10 if m==2 else 0 for m in range(1,11)}
    for label,month,n in (("equal",2,8),("unequal",2,24),("train",2,7),("validation",8,7),("target",10,7)):
        counts={m:n if m==month else 8 for m in values}
        expected=[dict(segment="Mill",target_month="2015-10",selected_model="historical_mean",
                  validation_mae=1.6667,forecast=1.6667,actual=0,absolute_error=1.6667,validation_months=3)]
        yield "q182",label,plant(values,counts),expected if n>=8 else []
"""
NOTE="""## Reading edition 5.0

This edition names the weighting unit in 11 model-comparison requests and makes the conventions for fitting, aggregation, eligibility and error explicit in the guide. See audit/weighting.json and GUIDE.md. For example, with six monthly means 0, 10, 0, 0, 0, 0, the constant forecast is 10/6 even if the second month has three times as many eligible records. With three validation means of zero the linear forecast has mean absolute error 46/21. A pooled record mean of 3.75 would reverse the model choice. Five tests check weighting and the three separate record minima.

The evaluation edition remains 4.6 for the original learned selectors and their measurements. This archive is for new runs. Do not combine scores across editions without matching the exact input and disclosing any previous exposure."""

def revise(role,manifest):
    v=data("Classic400-v4.9-"+role+"-local")
    before=list(map(json.loads,v["requests.jsonl"].splitlines()))
    assert v["requests.jsonl"].count(OLD.encode())==11
    v["requests.jsonl"]=v["requests.jsonl"].replace(OLD.encode(),NEW.encode())
    v["GUIDE.md"]+=("\n"+GUIDE+"\n").encode()
    after=list(map(json.loads,v["requests.jsonl"].splitlines()))
    changed=[]
    for q,r in zip(before,after,strict=True):
        if q["id"].startswith("c"):assert q==r
        else:
            assert parse(q)==parse(r)
            assert (q!=r)==(parse(r).op=="rolling_backtest_selection")
        if q!=r:changed.append(q["id"])
    assert len(changed)==11 and len(set(r["prompt"]for r in after))==400
    if role!="controller":
        patch(v,"README.md","Reading edition 4.9.","Reading edition 5.0.")
        return v
    print("changed",changed,"mean words",fmean(len(q["prompt"].split())for q in after))
    v["audit/weighting.json"]=(json.dumps(dict(ids=changed,old=OLD,new=NEW),indent=2)+"\n").encode()
    v["archives.json"]=(json.dumps(manifest,indent=2)+"\n").encode()
    v["classic/t4/guide.py"]=("from .revision import records as current\nGUIDE="+repr(v["GUIDE.md"].decode().rstrip())+"\n").encode()
    patch(v,"README.md","local controller v4.9","local controller v5.0")
    patch(v,"README.md","## Reading edition 4.9",NOTE+"\n\n## Earlier changes in 4.9")
    patch(v,"README.md","## Evaluation in v4.9","## Evaluation in v5.0")
    for p in ("README.md","classic/t4/verify.py"):
        patch(v,p,"124 constructed checks","129 constructed checks")
    patch(v,"classic/t4/verify.py","list(report_edges.validate()))==26","list(report_edges.validate()))==31")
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
