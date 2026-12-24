"""Resolve the remaining output and eligibility questions. The answer checks are unchanged."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
from statistics import fmean
import json,sys,subprocess,csv,io
from distribution.package import package,WORK,OUT
from ..t4.questions import parse
from ..t4.update import data,patch

STAGE=WORK/"classic48"
PREFIX="Classic400-v4.8-"
GUIDE="""A dated month in the answer uses YYYY-MM, including a window end. A calendar_month that groups the same month across years is the month number 1 through 12. For building readings, select the meter named in the request with cleaning_state equal to cleaned. Keep each retained building-day as one unit. For daily weather use only measurements for that site and day.

For a report restricted to matched records, a foreign key can make an existence check redundant. Count each eligible occurrence exactly once. This does not give you the attributes of the matching record. For example, when every parcel lists exactly one registered depot, counting registered parcels can use the parcel records alone. Reporting totals by depot name still requires the name mapping."""
NOTE="""## Reading edition 4.8

This revision states the minimum number of observed same-month pairs for the weather regression and the minimum history for a percentile threshold. Median imputation needs a retained target and at least two donors. The new guide specifies date formats and gives a foreign-key counting example. The scoring plans, records, table keys, programs, and answers have the same bytes as 4.6 and 4.7. Archive both wordings and identify the one used for each experiment. See audit/wording.csv for the changes from 4.6 to 4.7, and audit/eligibility.csv for changes since 4.7. The evaluator includes 22 additional constructed tests."""

def update(q):
    if q["id"][0]!="q":return q
    s=parse(q)
    p=q["prompt"]
    if s.op=="seasonal_median_imputation":
        p+=" The target month must also be retained. Report its value before masking as `actual`."
    if s.op=="rolling_threshold_detection":p+=" Omit a group with no retained month in the threshold period."
    if q["id"]=="q201":
        a="Include only groups with at least six retained months and positive sample variance of the monthly event share. Use only months with both a metric and an observed event rate for the regression and month count."
        b="For eligibility, fitting and the month count, use only retained months with both a metric and an observed event rate. Require at least six such pairs and positive sample variance of their event shares."
        assert a in p
        p=p.replace(a,b)
    p=p.replace("Rank index group groups","Rank index groups").replace("Rank product group groups","Rank product groups")
    p=p.replace("Score group-month anomalies using distance beyond the IQR divided by IQR.",
                "Use max(q1 minus value, 0, value minus q3) divided by (q3 minus q1) as the anomaly score.")
    p=p.replace("using `Unknown` for missing membership status",
                "keeping the literal category `Unknown` for an unavailable status")
    v=dict(q,prompt=p)
    assert parse(v)==s,(q["id"],s,parse(v))
    return v

def revise(role,manifest):
    name="Classic400-v4.7-"+role+"-local"
    v=data(name)
    items=list(map(json.loads,v["requests.jsonl"].splitlines()))
    after=list(map(update,items))
    assert len({q["prompt"]for q in after})==len(items)==400
    v["requests.jsonl"]="".join(json.dumps(x,ensure_ascii=False)+"\n"for x in after).encode()
    v["GUIDE.md"]+=("\n"+GUIDE+"\n").encode()
    if role!="controller":
        patch(v,"README.md","Reading edition 4.7.","Reading edition 4.8.")
        return v
    v["classic/t4/guide.py"]=("from .revision import records as current\nGUIDE="+repr(v["GUIDE.md"].decode().rstrip())+"\n").encode()
    v["classic/t4/report_edges.py"]=Path(__file__).with_name("report_edges.py").read_bytes()
    notes=io.StringIO()
    w=csv.writer(notes,lineterminator="\n")
    w.writerow(["id","revised","v47_sha256","v48_sha256"])
    for a,b in zip(items,after,strict=True):
        w.writerow([a["id"],int(a!=b),*(sha256(x["prompt"].encode()).hexdigest()for x in (a,b))])
    v["audit/eligibility.csv"]=notes.getvalue().encode()
    print("changed",sum(a!=b for a,b in zip(items,after)),"mean words",fmean(len(z["prompt"].split())for z in after))
    v["archives.json"]=(json.dumps(manifest,indent=2)+"\n").encode()
    patch(v,"README.md","local controller v4.7","local controller v4.8")
    patch(v,"README.md","## Reading edition 4.7",NOTE+"\n\n## Earlier changes in 4.7")
    patch(v,"README.md","## Evaluation in v4.7","## Evaluation in v4.8")
    patch(v,"README.md","98 constructed checks","120 constructed checks")
    patch(v,"classic/t4/verify.py","98 constructed checks","120 constructed checks")
    patch(v,"classic/t4/verify.py","    assert len(list(boundaries.validate()))==25",
          "    from . import report_edges\n    assert len(list(report_edges.validate()))==22\n    assert len(list(boundaries.validate()))==25")
    return v

def build():
    manifest=[]
    for role in ("selection","practice","controller"):
        name=PREFIX+role+"-local"
        v=revise(role,manifest)
        if role=="controller":
            old=data("Classic400-v4.6-controller-local")
            for k,x in old.items():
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
