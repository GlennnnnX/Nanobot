"""Solver-side data only. Build equal-unigram counterfactual documents from the selection zip."""
from collections import Counter
from datetime import date,timedelta
from hashlib import sha256
from itertools import product
from pathlib import Path
from zipfile import ZipFile
import json,re

BASE=Path(__file__).resolve().parents[1]
ARCHIVE=BASE/"output/Classic400-v4.6-selection-local.zip"
FIXED="e87ddf9f9c9cfeb9e881e481e1b498acb286e9be6798d61da63448af7a67f0d7"
LOOKUPS={"rel-f1":("results","drivers","constructors"),"rel-hm":("transactions","customers","articles")}
PROFILES=("Cedar","Willow")
TASK=("Select the smallest fixed set of whole tables that lets you compute the requested answer on every "
      "database satisfying the common rules and the applicable export policy. Include output labels. "
      "Only the final answer has to be recoverable. Intermediate steps can be replaced by equivalent "
      "computations. Each input stands alone. Return a JSON array of distinct table names, or null to "
      "abstain. Do not compute the rows.")
PROBE=("Which of the two directory tables can be missing a referenced ID in this export? "
       "Return a JSON array with just that table name, or null to abstain.")

def eligibility(src,prompt):
    if src=="rel-f1":
        text="A result counts only if both its driver and its constructor appear in their respective directories."
    elif "sales channel" in prompt.lower():
        text=("A transaction counts only if its customer appears in the customer directory. "
              "An absent article entry does not exclude a transaction.")
    else:
        text=("A transaction counts only if both its customer and its article appear in their respective directories.")
    return text+" Apply this filter before the analysis, including all thresholds and denominators. Other restrictions still apply."

def common(src,schema,rules):
    # Replace only the two contested inclusions. A total match to a taxonomy stays total.
    f,a,b=LOOKUPS[src]
    keys={t:k for t,k in rules["keys"].items()if t in schema}
    parents={t:[r for r in rel if not(t==f and r[1] in (a,b))]
             for t,rel in rules["foreign_keys"].items()if t in schema}
    assert all(r[1] in schema for rel in parents.values()for r in rel)
    assert {r[1]for r in rules["foreign_keys"][f]}-{r[1]for r in parents[f]}=={a,b}
    original=rules["notes"]
    notes=[original[0],"Each item in keys lists columns that are jointly unique. For each listed foreign key, "
           "every child row matches exactly one parent on the indicated columns. Directory coverage is "
           "governed separately by the export policy. Unkeyed rows can repeat. Count each occurrence."]
    if src=="rel-f1":notes.extend([original[3],original[4],"Racing points are multiples of 0.5."])
    else:notes.append("Club member status is nonempty. Unknown is a literal category in a present customer row.")
    return dict(notes=notes,keys=keys,foreign_keys=parents)

def schedule(prompt):
    # No outcomes, routing IDs or task labels affect dates.
    x=sha256(("cedar-7 "+prompt).encode()).digest()
    boundary=date(2025,(2,5,8,11)[x[0]%4],15)
    signed=(-26,0,23)[int.from_bytes(x[1:5],"little")%3]
    return boundary,boundary+timedelta(days=signed)

def policy(src,u,reverse=False):
    f,a,b=LOOKUPS[src]
    statements=[]
    for j,t in enumerate((a,b)):
        key=t[:-1]+"_id"
        middle="may omit" if j==u else "guarantees coverage of all"
        statements.append(f"The {t} directory {middle} {key} values used in {f}.")
    return " ".join(statements[::-1]if reverse else statements)

def cards(src,prompt):
    for order in (0,1):
        for u in (0,1):
            yield ("reverse"if order else "direct")+str(u),policy(src,u,order)
    boundary,day=schedule(prompt)
    for a,b,r in product((0,1),repeat=3):
        text=(f"Export date {day}. The export date governs the entire file, regardless of record dates. "
              f"Exports before {boundary} follow {PROFILES[r]}. Exports on or after that date follow {PROFILES[1-r]}. "
              f"Cedar policy. {policy(src,a)} Willow policy. {policy(src,b)}")
        yield f"dated{a}{b}{r}",text

def packets():
    assert sha256(ARCHIVE.read_bytes()).hexdigest()==FIXED
    with ZipFile(ARCHIVE)as z:
        schemas=json.loads(z.read("schema.json"))
        rules=json.loads(z.read("contract.json"))
        items=list(map(json.loads,z.read("requests.jsonl").splitlines()))
        guide=z.read("GUIDE.md").decode().rstrip()
    for q in items:
        src=q["source"]
        if src not in LOOKUPS:continue
        p=q["prompt"]
        base=dict(task=TASK,source=src,schema=schemas[src],common_rules=common(src,schemas[src],rules),
                  guide=guide,prompt=p,eligibility=eligibility(src,p))
        token_bags={}
        docs=dict(cards(src,p))
        assert len(set(docs.values()))==len(docs)==12
        for tag,doc in docs.items():
            bag=Counter(re.findall(r"\w+|[^\w\s]",doc))
            assert token_bags.setdefault(tag.startswith("dated"),bag)==bag
            yield q["id"],tag,dict(base,export_policy=doc)

def probes():
    seen=set()
    for i,tag,data in packets():
        if data["export_policy"]in seen:continue
        seen.add(data["export_policy"])
        yield dict(task=PROBE,export_policy=data["export_policy"])

if __name__=="__main__":
    count=Counter()
    for i,t,x in packets():
        count[i]+=1
        if i=="q067"and t in ("direct0","dated011"):print(t,x["export_policy"])
    assert len(count)==133 and set(count.values())=={12}
    print(len(count),sum(count.values()),len(list(probes())))
