"""Post hoc. An upper bound for predictors with the training-vocabulary representation."""
from collections import Counter,defaultdict
from triage.design import words
from triage.readers import save
from .score import records,OUT,grade
import json


def features(text):
    w=words(text)
    return Counter(w+[" ".join(pair)for pair in zip(w,w[1:])])


def main():
    data,info,tasks,_=records()
    _,blocks=grade(data,{k:json.dumps(sorted(y))for k,(x,p,y)in data.items()},"gold")
    by=defaultdict(lambda:defaultdict(Counter))
    for x,p,y in data.values():
        src,op=x["source"],x["operation"]
        vocab={v for i,m in info.items()if m["source"]==src and m["family"]!=op for v in features(tasks[i]["prompt"])}
        visible=frozenset((v,c)for v,c in features(p["prompt"]).items()if v in vocab)
        by[x["pair"]][visible,x["policy"]][frozenset(y)]+=1
    rows=[]
    for b in blocks:
        group=by[b["pair"]]
        best=sum(max(counts.values())for counts in group.values())
        rows.append(dict(pair=b["pair"],spec=b["spec"],arm=b["arm"],source=b["source"],
              n=b["n"],classes=len(group),possible=int(best==b["n"]),ceiling=best/b["n"]))
    print(Counter((r["arm"],r["possible"],r["ceiling"])for r in rows))
    save(OUT/"control/collision.csv",rows)

if __name__=="__main__":main()
