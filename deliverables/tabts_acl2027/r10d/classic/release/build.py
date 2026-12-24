"""Versioned patch over immutable v4.5 releases. No edits to any answer or SQL."""
from pathlib import Path
import json,subprocess,sys
from hashlib import sha256
from zipfile import ZipFile
from distribution.package import WORK,OUT,package
from ..t4.update import data,patch

HERE=Path(__file__).resolve().parent
STAGE=WORK/"classic46"
PREFIX="Classic400-v4.6-"
CUTOFF="Use only completed months strictly before the month containing 2020-03-15"
OLD="Use the pre-2020-03-15 monthly values"
RATES='''        group=average([(t,v)for t,v in correct if t["selected"]==(label=="separated")],"id")
        result[label+"_questions"]=len(group)
        result[label+"_question_macro"]=fmean(group.values()) if group else None
'''

def controller(d):
    for file in ("shape","fixtures","loggrade"):
        d["classic/t4/"+file+".py"]=(HERE/(file+".py")).read_bytes()
    schemas={}
    for ref in map(json.loads,d["reference.jsonl"].splitlines()):
        fields={k:"text"if type(v)is str else "number"for k,v in ref["answer"][0].items()}
        schemas[ref["id"]]=[fields,ref["keys"]]
    d["row-schema.json"]=(json.dumps(schemas,sort_keys=True)+"\n").encode()
    f="classic/t4/dispatch.py"
    patch(d,f,"from .score import ROOT","from .score import ROOT\nfrom .shape import validate")
    patch(d,f,'            elif not all(type(v)is dict for v in val):\n                raise ValueError("row objects required")',
          '            else:validate(uid,val)')
    patch(d,"classic/t4/boundaries.py","def examples():","def examples():\n    from .fixtures import examples46\n    yield from examples46()")
    f="classic/t4/routing.py"
    patch(d,f,'m["abstained"]','m["null_rate"]')
    patch(d,f,'    print("400 selection','    from . import loggrade\n    loggrade.tests()\n    print("400 selection')
    f="classic/t4/verify.py"
    patch(d,f,"93 constructed","98 constructed")
    patch(d,f,"boundaries.validate()))==20","boundaries.validate()))==25")
    patch(d,f,"    if not __debug__:raise RuntimeError('enable assertions')\n","")
    f="classic/t4/score.py"
    patch(d,f,'        result[label+"_both"]=sum(subset)','        result[label+"_both"]=sum(subset)\n'+RATES.rstrip())
    for file in ("score","practice"):
        patch(d,"classic/t4/"+file+".py","abstained=sum(","null_outputs=sum(")
    f="classic/t4/select.py"
    patch(d,f,'abstained=int(abstained)','null_rate=int(abstained)')
    patch(d,f,'"f1","abstained"','"f1","null_rate"')
    doc=d["README.md"].decode().replace("v4.5\n\nThis","v4.6\n\nThis").replace("93 constructed","98 constructed")
    doc=doc.split("    record, status")[0]+'''    print(json.dumps({"id": uid, "raw": raw}))
```

The wire reply is a bare JSON array or null. A selection array lists distinct schema relation names. A practice array lists answer rows. A valid empty selection proposes a zero-table solution. An empty answer asserts that no rows qualify. Use null to abstain. A refusal and an invalid reply are different statuses.

'''+(HERE/"changes.md").read_text()+"\nThe dispatcher limits"+doc.split("The dispatcher limits")[1]
    doc=doc.replace("## Score submissions","## Unit tests on private normalized submissions")
    doc=doc.replace("Use null on a refusal or parse failure.","In normalized metric tests only, use null on a refusal or parse failure.")
    d["README.md"]=doc.encode()

def write():
    records=[]
    for role in ("selection","practice","controller"):
        old=data("Classic400-v4.5-"+role+"-local")
        d=old.copy()
        patch(d,"requests.jsonl",OLD,CUTOFF)
        if role=="controller":
            controller(d)
            d["archives.json"]=(json.dumps(records,indent=2)+"\n").encode()
            assert all(d[f]==old[f]for f in ("inventory.csv","reference.jsonl","audit/reductions.jsonl"))
        else:
            doc=d["README.md"].decode()
            doc=doc.split("The controller writes")[0]if role=="selection"else doc.split("The controller records")[0]
            doc+="The controller stores id and raw, the unedited wire reply as a string, for each request. Use classic.t4.loggrade with all 400 cases. Report submitted, explicit abstention and invalid counts. Keep this research copy within the group pending release review.\n"
            d["README.md"]=doc.encode()
        name=PREFIX+role+"-local"
        package(name,d)
        zipfile=OUT/(name+".zip")
        with ZipFile(zipfile)as z:z.extractall(STAGE/role)
        records.append(dict(name=zipfile.name,purpose=role,sha256=sha256(zipfile.read_bytes()).hexdigest()))
    (OUT/(PREFIX+"SHA256SUMS")).write_text("".join(r["sha256"]+"  "+r["name"]+"\n"for r in records))

if __name__=="__main__":
    write()
    cmd=[sys.executable,"-uB","-m","classic.t4.verify","--archives",str(OUT)]
    if "--full"in sys.argv:cmd.append("--full")
    subprocess.run(cmd,cwd=STAGE/"controller",check=True)
