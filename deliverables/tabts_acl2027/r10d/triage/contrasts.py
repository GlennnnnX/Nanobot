"""Retrieval on different requests from the same schema and analytical operation."""
from collections import Counter,defaultdict
from itertools import combinations
from pathlib import Path
from statistics import fmean
import csv,json,re

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BANK=ROOT/"work.nosync/classic46/controller"
OUT=ROOT/"results/graded/contrast"
ITEMS=OUT.parent/"utility/per-request.csv"


def read(f):
    with f.open()as h:return list(csv.DictReader(h))


def save(name,rows):
    with (OUT/(name+".csv")).open("w")as f:
        w=csv.DictWriter(f,list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def distance(a,b):
    costs=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        prev=costs
        costs=[i]
        for j,y in enumerate(b):
            costs.append(min(prev[j+1]+1,costs[-1]+1,prev[j]+(x!=y)))
    return costs[-1]


def objects(name):
    return {r["id"]:r for r in map(json.loads,(BANK/name).read_text().splitlines())}


def contrasts():
    inputs=objects("requests.jsonl")
    full=objects("reference.jsonl")
    plans=objects("audit/reductions.jsonl")
    cells=defaultdict(list)
    sql={}
    target={}
    properties={}
    for x in read(BANK/"inventory.csv"):
        i=x["id"]
        q=inputs[i]["prompt"]
        cells[x["source"],x["family"]].append(i)
        sql[i]=x["sql_group"]
        target[i]=frozenset(plans[i]["kept"])
        properties[i]=dict(fields=set(full[i]["answer"][0]),
                           dates=Counter(re.findall(r"\d{4}-\d\d-\d\d",q)),
                           numbers=Counter(re.findall(r"\d+(?:\.\d+)?",q)),
                           mentions=plans[i]["named"],
                           words=re.findall(r"\w+|[^\s\w]",q.lower()))
    assert len(cells)==129 and sum(len(set(target[i]for i in g))>1 for g in cells.values())==51
    rows=[]
    for (src,op),group in sorted(cells.items()):
        for a,b in combinations(sorted(group),2):
            if sql[a]==sql[b]:continue
            x,y=properties[a],properties[b]
            u,v=target[a],target[b]
            rows.append(dict(a=a,b=b,source=src,family=op,sql=" ".join(sorted([sql[a],sql[b]])),
                            changed=int(u!=v),size=int(len(u)==len(v)),
                            **{k:int(x[k]==y[k])for k in ("fields","dates","numbers","mentions")},
                            distance=distance(x["words"],y["words"]),added=" ".join(sorted(v-u)),removed=" ".join(sorted(u-v))))
    return rows,cells,target


def predict():
    data=defaultdict(dict)
    for r in read(ITEMS):
        if r["budget"]not in ("blind","3","k")or r["method"]=="random":continue
        k=tuple(r[c]for c in ("fold","method","train","budget"))
        assert r["id"]not in data[k]
        data[k][r["id"]]=None if int(r["invalid"])+int(r["abstained"])else frozenset(r["chosen"].split())
    assert all(len(items)==400 for items in data.values())
    return data


def stats(pairs,groups,target,pred):
    mix=defaultdict(list)
    for z in pairs:
        a,b=z["a"],z["b"]
        u,v=target[a],target[b]
        x,y=pred[a],pred[b]
        ok=x is not None and y is not None
        src,op=z["source"],z["family"]
        cell=groups[src,op]
        def shuffled(choices):
            counts=Counter(pred[i]for i in choices)
            return counts[u]*(counts[v]-int(u==v))/(len(choices)*(len(choices)-1))
        allnull=shuffled(cell)
        local=shuffled([i for i in cell if len(target[i])==len(u)])if z["size"]else None
        mix[src,op,z["sql"]].append(dict(endpoints=(int(x==u)+int(y==v))/2,
            exact=int(x==u and y==v),coverage=int(ok and u<=x and v<=y),
            direction=int(ok and y-x==v-u and x-y==u-v),changes=int(ok and x!=y),
            invalid=int(not ok),shuffled=allnull,within_size=local))
    by=defaultdict(list)
    for (src,op,g),items in mix.items():by[src,op].append(items)
    def metrics(cell):
        fields=cell[0][0]
        return {f:fmean(fmean(q[f]for q in sub)for sub in cell)
                for f in fields if all(q[f] is not None for sub in cell for q in sub)}
    units=[dict(source=s,family=o,**metrics(cell))for (s,o),cell in by.items()]
    cols=("endpoints","exact","coverage","direction","changes","invalid","shuffled","within_size")
    summary={k:fmean(q[k]for q in units)if all(k in q for q in units)else ""for k in cols}
    return dict(cells=len(by),sql_pairs=len(mix),pairs=len(pairs),**summary)


def main():
    OUT.mkdir(exist_ok=True,parents=True)
    pairs,cells,target=contrasts()
    save("pairs",pairs)
    methods=predict()
    summary=[]
    nearest=[]
    for key in ("same","changed","size","fields","dates","numbers","mentions","tight","same-size-mentions"):
        rows=[]
        for z in pairs:
            if key=="same":keep=not z["changed"]
            elif key=="changed":keep=z["changed"]
            elif key=="tight":keep=all(z[k]for k in ("changed","size","fields","numbers","dates"))
            elif key=="same-size-mentions":keep=all(z[k]for k in ("changed","size","mentions"))
            else:keep=z["changed"]and z[key]
            if keep:rows.append(z)
        if not rows:continue
        closest={}
        for z in sorted(rows,key=lambda r:(r["distance"],r["a"],r["b"])):
            closest.setdefault((z["source"],z["family"]),z["sql"])
        selected=[z for z in rows if z["sql"]==closest[z["source"],z["family"]]]
        nearest.extend(dict(rule=key,**v)for v in selected)
        for scope,pool in (("all",rows),("nearest",selected)):
            for (fold,method,train,budget),pred in sorted(methods.items()):
                summary.append(dict(rule=key,scope=scope,fold=fold,method=method,train=train,budget=budget,
                                    **stats(pool,cells,target,pred)))
    save("nearest",nearest)
    save("results",summary)
    for r in summary:
        if r["method"]=="lex"and r["train"]=="kept"and r["scope"]=="all"and r["budget"]=="blind":
            print(r["rule"],r["cells"],r["sql_pairs"],r["pairs"],*(round(r[k],4)for k in ("endpoints","exact","coverage","direction","changes","shuffled")))


if __name__=="__main__":main()
