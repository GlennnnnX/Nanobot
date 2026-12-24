"""A new solver edition after the two blind readings. Regenerate no SQL, state or answer."""
from hashlib import sha256
from statistics import fmean
from zipfile import ZipFile
import csv,io,json,re,subprocess,sys
from distribution.package import OUT,WORK,package
from ..t4.questions import parse
from ..t4.update import data,patch

STAGE=WORK/"classic47"
PREFIX="Classic400-v4.7-"
BASIC=("INTEGER is a signed 32-bit integer. DOUBLE is a finite binary64 value. A listed foreign key guarantees "
       "exactly one match per child. Its existence does not supply any attributes of the matching row.")
GUIDE="""Each request is independent. Choose tables separately for that request if asked to select tables. A table is available as a whole. Count only the information needed for the final answer, including its labels. You may replace intermediate computations by any equivalent method. In a proposed table set, order does not matter.

For a top-three report, break ties in its selection score by segment in ascending order, then by the reported time or period key in ascending order. If a lag is selected, compare signed correlations by their absolute values after rounding them to six decimal places. Within a group, prefer the shorter lag on a tie. Between groups, prefer the earlier segment in text order. Display the signed correlation using the selected six-place value.

In every lagged comparison, both months of a pair must survive the monthly record minimum for that group. A lag of one means the preceding calendar month. Do not close gaps. An event share of zero is an observed value. An undefined share supplies no predictor. For example, if January and March qualify and February does not, March has no usable February predictor at lag one. It can still pair with January at lag two.

When reporting four decimal places, convert the selected value to DECIMAL(30,10) and then round to four places, with half ties away from zero. Use the precision specified in the request for any earlier comparison. The seven dashboard coverage requests with an explicit exact-half rule round the exact count ratio directly. Counts are integers. Trailing zeros in a JSON number are optional."""
NOTE="""## Reading edition 4.7

This edition follows a blind implementation audit. Shared display and top-three conventions have moved into the guide. The time-lag example specifies when a pair exists and how to resolve ties. A coverage report asks for counts, including the racing reports on rows eligible for position gain. A qualifying row has one classified result under this contract. That inclusion is a property of the benchmark and may fail on an external archive. The solver must still recover the date, group and any other required conditions.

The three retail monthly rules in q341, q342 and q355 use the March 2020 boundary. The implementation truncates an internal March date to the first day of its month. Individual transaction cutoffs elsewhere remain literal. All question identifiers, reference SQL strings, answers, data, test plans and label files are unchanged from 4.6. Report this edition separately from results on older prompts. The historical patch flags in inventory.csv refer to earlier corrections. See audit/wording.csv for this edition's request changes."""
TIE=" For any selection limited to three rows, break equal raw selection scores by `segment` ascending and then by the reported month or period key ascending."
OLD=("Define position gain as qualifying.position minus results.position_order. Join qualifying and results on race, driver and constructor. "
     "Include only entries with a match on all three keys. Every qualifying entry in these data has a matching classified result. "
     "Classified ranks are never null. A result can lack a grid entry.")
NEW=("A result is eligible for position gain when race, driver and constructor match a qualifying entry. Every qualifying entry has "
     "exactly one matching result. A result can lack a qualifying entry. Only the count of eligible records enters this report.")

def prompt(q):
    if q["id"][0]!="q":return q
    s=parse(q)
    p=q["prompt"].split(" For display only, convert")[0]
    if not re.search(r"\d",p.split(". ",1)[0]):p=p.split(". ",1)[1]
    p=p.replace(TIE,"").replace("Clarifications: ","")
    if s.op=="coverage_gap_detection":
        if s.src=="azure-pdm":
            what="count machine-days by month and machine model for the machine-day mean "+s.field+" series"
        elif s.src=="bdg2":
            what="count building-days by month and primary space usage for the daily "+s.field+" reading series"
        elif s.src=="rel-f1":
            condition="eligible for position gain"if s.field=="position gain"else "with a completed laps value"
            what="count driver-race results "+condition+" by month and constructor"
            if s.field=="position gain":
                assert OLD in p
                p=p.replace(OLD,NEW)
        else:
            assert s.src=="rel-hm"
            what="count transactions by month and "+("sales channel and club-member status"if s.field=="sales channel"else s.field)
        p,n=re.subn("form one calendar-month mean of [^;]+(?=;)",what,p)
        assert n==1
    p=re.sub(r"; ([a-z])",lambda m:". "+m[1].upper(),p)
    p=p.replace("driver-race race points","driver-race points").replace("transaction price per transaction per ","transaction price by ")
    p=p.replace("transaction price per transaction","transaction price")
    p=p.replace("using `Unknown` when missing","keeping the literal category `Unknown`")
    r=dict(q,prompt=p)
    assert parse(r)==s,(q["id"],s,parse(r))
    return r

def change(d,role):
    original=list(map(json.loads,d["requests.jsonl"].splitlines()))
    revised=list(map(prompt,original))
    assert len(revised)==400 and sum(x!=y for x,y in zip(original,revised))==393
    assert len({r["prompt"]for r in revised})==400
    text=lambda v:"".join(json.dumps(r,ensure_ascii=False)+"\n"for r in v).encode()
    d["requests.jsonl"]=text(revised)
    geo=json.loads(d["contract.json"])
    geo["notes"].append(BASIC)
    d["contract.json"]=(json.dumps(geo,indent=2)+"\n").encode()
    d["GUIDE.md"]+=("\n"+GUIDE+"\n").encode()
    if role!="controller":
        d["README.md"]+=b"\nReading edition 4.7. The shared guide and contract are part of each request.\n"
        return
    d["classic/t4/guide.py"]=("from .revision import records as current\nGUIDE="+repr(d["GUIDE.md"].decode().rstrip())+"\n").encode()
    patch(d,"classic/t3/contract.py","RULES=dict(","NOTES.append("+repr(BASIC)+")\nRULES=dict(")
    from ..t3.contract import lint
    patch(d,"classic/t4/verify.py","in items])==52","in items])=="+str(lint(revised)))
    patch(d,"README.md","local controller v4.6","local controller v4.7")
    patch(d,"README.md","## Evaluation in v4.6",NOTE+"\n\n## Evaluation in v4.7")
    changes=io.StringIO()
    w=csv.writer(changes,lineterminator="\n")
    w.writerow(["id","v46_words","v47_words","revised","v46_sha256","v47_sha256"])
    for a,b in zip(original,revised,strict=True):
        w.writerow([a["id"],len(a["prompt"].split()),len(b["prompt"].split()),int(a!=b),
                    *(sha256(z["prompt"].encode()).hexdigest()for z in (a,b))])
    d["audit/wording.csv"]=changes.getvalue().encode()
    print("words",*(round(fmean(len(q["prompt"].split())for q in series),2)for series in (original,revised)))

def write():
    manifest=[]
    for role in ("selection","practice","controller"):
        old=data("Classic400-v4.6-"+role+"-local")
        d=old.copy()
        change(d,role)
        if role=="controller":
            d["archives.json"]=(json.dumps(manifest,indent=2)+"\n").encode()
            for k in ("inventory.csv","reference.jsonl","audit/reductions.jsonl","audit/minimum.jsonl"):
                assert d[k]==old[k]
            assert all(d[k]==v for k,v in old.items()if k.startswith(("panels/","tables/")))
        name=PREFIX+role+"-local"
        package(name,d)
        path=OUT/(name+".zip")
        with ZipFile(path)as z:z.extractall(STAGE/role)
        manifest.append(dict(name=path.name,purpose=role,sha256=sha256(path.read_bytes()).hexdigest()))
    (OUT/(PREFIX+"SHA256SUMS")).write_text("".join(v["sha256"]+"  "+v["name"]+"\n"for v in manifest))

if __name__=="__main__":
    write()
    subprocess.run([sys.executable,"-uB","-m","classic.t4.verify","--archives",str(OUT),
                   *(["--full"]if "--full"in sys.argv else [])],cwd=STAGE/"controller",check=True)
