"""A one-call orientation rule and an equal-marginal control on balanced presentations."""
from argparse import ArgumentParser
from itertools import product
from math import prod
from pathlib import Path
from statistics import mean

from grounding.report import interval
from states.archive import read,save
from study.summary import load,write_csv
from .reader import load_keys
from .reversal import VERSIONS
from .source import OUT,forms,norm


def choose(rows,question):
    words=" "+norm(question)+" "
    counts=[sum(1 for s in set(map(norm,row))if s and " "+s+" "in words)for row in rows]
    tie=counts==counts[::-1]
    return int(rows>rows[::-1]if tie else counts<counts[::-1]),int(tie)


def prepare(home,split):
    for k,t in load_keys(home,split):
        choices=[]
        views=forms(t["rows"],k)
        for v in VERSIONS:
            for q in t["questions"]:
                x,tied=choose(views[v],q)
                assert choose(views[v][::-1],q)==(1-x,tied)
                choices.append([x,tied])
        yield dict(uid=k["uid"],choices=choices)


def outcomes(bits):
    early=[z[0]for z in bits]
    late=[z[1]for z in bits]
    raw=min(early)*min(late)
    gain=(min(early)+min(late))/2-raw
    assert gain==abs(min(early)-min(late))/2
    return dict(raw=raw,early=min(early),late=min(late),gain=gain,upper=min(map(max,bits)),
                accuracy=mean(early),opposite=mean(late),balanced=mean(early+late),
                single=mean(early)-mean(late),joint=min(early)-min(late),
                independent=prod(map(mean,bits)))


def theorem():
    for seq in product((0,1),repeat=12):
        pairs=list(zip(seq[::2],seq[1::2]))
        z=outcomes(pairs)
        assert z["raw"]<=z["raw"]+z["gain"]<=z["upper"]
        assert z["raw"]<=z["independent"]<=z["upper"]


def score(split):
    ref={(z["uid"],z["reader"],z["metric"]):z for z in load(OUT/(split+"-flip.csv"))}
    assert len(ref)==(1193 if split=="test"else 630)*5
    def seq(name):
        return read(OUT/(split+"-"+name+".jsonl.gz"))
    for r in ("wiki","sqa","tapex"):
        for k,policy,x,y in zip(seq("keys"),seq("head"),seq(r),seq(r+"-flip"),strict=True):
            assert k["uid"]==policy["uid"]==x["uid"]==y["uid"]
            views=forms(k["ranks"],k)
            items={(p["view"],p["q"]):p for p in x["predictions"]+y["predictions"]if p.get("layout","display")=="display"}
            choice=policy["choices"]
            assert len(choice)==6
            split_pair=sum(a[0]!=b[0]for a,b in zip(choice[::2],choice[1::2]))
            hist={"value":[]}
            if r!="tapex":
                hist["cell"]=[]
            near=[]
            for l,(side,tied)in enumerate(choice):
                i,q=divmod(l,2)
                rows=views[VERSIONS[i]]
                if tied:
                    assert side==int(rows>rows[::-1])
                a=k["positions"][q]
                j=k["column"]
                near.append((len(rows)-1-a if side else a)/(len(rows)-1))
                for answers in hist.values():
                    answers.append([])
                for flip in (side,1-side):
                    obs=items["flip"+str(i)if flip else VERSIONS[i],q]
                    if r=="tapex":
                        rank=obs["rank"]
                    else:
                        cells=obs["cells"]
                        u=len(rows)-1-a if flip else a
                        hist["cell"][-1].append(int(cells==[[u,j]]))
                        rank=-1
                        if len(cells)==1:
                            row,c=cells[0]
                            rank=rows[-row-1 if flip else row][c]
                    hist["value"][-1].append(int(rank==rows[a][j]))
            for metric,bits in hist.items():
                z=ref.pop((k["uid"],r,metric))
                result=outcomes(bits)
                assert result["raw"]==z["raw"]and result["balanced"]==z["successes"]/12
                yield dict(reader=r,metric=metric,uid=k["uid"],table=k["table"],compact=z["compact"],
                    strict=z["strict"],ties=sum(p[1]for p in choice),split_pair=split_pair,
                    position=mean(near),shared=float(z["shared"]),**result)
    assert not ref


def summary(data):
    for r,m in sorted({(v["reader"],v["metric"])for v in data}):
        for view in ("all","compact","strict"):
            v=[x for x in data if x["reader"]==r and x["metric"]==m and (view=="all"or x[view])]
            assert len(v)==len({x["table"]for x in v})
            rate=dict(reader=r,metric=m,view=view,tables=len(v))
            for f in list(v[0])[6:]:
                values=[z[f] for z in v]
                rate[f]=round(mean(values),8)
                if f in ("single","joint"):
                    lo,hi=("","")
                    if min(values)<max(values)and m=="value":
                        lo,hi=interval(values)
                    rate[f+"_lo"],rate[f+"_hi"]=lo,hi
            yield rate


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("split",choices=("dev","test"))
    p.add_argument("--prepare",type=Path)
    a=p.parse_args()
    if a.prepare:
        seq=list(prepare(a.prepare,a.split))
        save(OUT/(a.split+"-head.jsonl.gz"),seq)
        print(len(seq),"tables with six orientation choices each")
    else:
        theorem()
        data=list(score(a.split))
        rates=list(summary(data))
        write_csv(OUT/(a.split+"-choice.csv"),data)
        write_csv(OUT/(a.split+"-choice-rates.csv"),rates)
        for z in rates:
            if z["view"]=="all":
                print(*(z[k]for k in "reader metric tables balanced accuracy opposite raw early late upper".split()))
