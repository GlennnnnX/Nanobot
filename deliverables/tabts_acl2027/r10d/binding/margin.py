"""Single accuracy, exact groups, intermediate losses and paired changes under sorting."""
from collections import Counter,defaultdict
from itertools import combinations
from math import comb
from statistics import mean

from grounding.report import interval
from history import score
from history.reader import layouts as versions
from states.archive import read
from study.summary import load,write_csv
from .reorder import layouts,gold
from .reversal import reversed_tables,VERSIONS
from .source import OUT

STEPS=("source","update","order","joint","pass")


def compare(table,article,full,clean,t,x,rows):
    h={(z["view"],z["q"],z.get("layout","display")):z for z in x}
    assert len(h)==len(x)
    a,b=[],[]
    first="pass"
    for state,shown,restored,loc in rows:
        for q in (0,1):
            i,j=loc(shown,q)
            expected=t[shown][i][j]
            for mode,key,flags in [("display",shown,a),("sorted",restored,b)]:
                p=h[key,q,mode]
                if "rank"in p:
                    v=p["rank"]
                else:
                    cells=p["cells"]
                    v=t[key][cells[0][0]][cells[0][1]]if len(cells)==1 else -1
                flags.append(int(v==expected))
            if not a[-1]and first=="pass":
                first=state
    w=sum(y>z for y,z in zip(b,a))
    l=sum(y<z for y,z in zip(b,a))
    assert w-l==sum(b)-sum(a)and min(a)==int(first=="pass")
    return dict(table=table,page=article,compact=full,clean=clean,strict=full and clean,
                initial=first,m=len(a),raw=sum(a),sort=sum(b),rescued=w,broken=l)


def lookup(split,r,flip):
    def stream(s):
        return read(OUT/(split+"-"+s+".jsonl.gz"))
    lengths=load(OUT/(split+"-lengths.csv"))
    data=[stream("keys"),lengths,stream(r)]
    if flip or r!="tapex":
        data.append(stream(r+("-flip"if flip else "-order")))
    for k,size,x,*extra in zip(*data,strict=True):
        assert all(y["uid"]==k["uid"]for y in [size,x,*extra])
        p=[z for y in [x,*extra]for z in y["predictions"]]
        clean=not any(k[z]for z in ("article","matrix","unknown","wording","group"))
        full=size["compact"]
        t=layouts(k,k["ranks"])
        if flip:
            t.update(reversed_tables(k,k["ranks"]))
        def locate(v,q):
            if v.startswith("flip"):
                i,j=gold(k,VERSIONS[int(v[4])],q)
                return len(t[v])-1-i,j
            return gold(k,v,q)
        rows=[("source","source","source",locate)]
        rows.extend(("update",s,s,locate)for s in VERSIONS[1:])
        if flip:
            rows.extend(("order"if not i else "joint","flip"+str(i),s,locate)for i,s in enumerate(VERSIONS))
        else:
            rows.extend(("order","order"+str(i),"source",locate)for i in range(2))
            rows.extend(("joint","move"+str(i),s,locate)for i,s in enumerate(VERSIONS[1:]))
        if r=="tapex":
            needed={v for _,v,_,_ in rows}
            full=not x["clipped"]and all(z["tokens"]<=1024 for z in p if z["view"]in needed)
        yield compare(k["table"],k["cluster"],full,clean,t,p,rows)


def archive(r,flip):
    src=score.OUT
    markup={z["index"]:z for z in load(src/"markup.csv")}
    for k,x,n in zip(score.keys(),read(src/(r+".jsonl.gz")),read(src/"lengths.jsonl.gz"),strict=True):
        def locate(v,q):
            return score.coordinates(k,v,q)
        rows=[("source","00","00",locate),("update","10","10",locate)]
        if flip:
            rows.extend([("order","01","00",locate),("joint","11","10",locate)])
        info=next(z for z in score.readers(k,r,x,n)if z["metric"]=="value")
        z=markup[info["index"]]
        clean=info["unique"]and z["th0"]and z["th1"]and not info["templates"]and not any(
                  z[j]for j in ("unknown","title_match","id_match","matrix_match"))
        y=compare(k["index"],k["article"],info["compact"],clean,versions(k,k["arrays"]),x["predictions"],rows)
        assert (y["raw"]==y["m"])==info["joint"if flip else "native"]
        assert y["sort"]/y["m"]==info["sorted_single"]
        yield y


def rates(g,keys):
    m=keys["m"]
    n=len(g)
    assert n==len({z["table"]for z in g})and all(z["m"]==m for z in g)
    g=sorted(g,key=lambda z:z["table"])
    x=dict(**keys,tables=n,pages=len({z["page"]for z in g}))
    for mode in ("raw","sort"):
        x[mode]=sum(z[mode]for z in g)
        x[mode+"_all"]=sum(z[mode]==m for z in g)
    for f in ("rescued","broken"):
        x[f]=sum(z[f]for z in g)
    for s in STEPS:
        y=[z for z in g if z["initial"]==s]
        x["start_"+s]=len(y)
        x["end_"+s]=sum(z["sort"]==m for z in y)
    for label,test in [("gain",lambda i,j:i<m==j),("loss",lambda i,j:i==m>j),("neither",lambda i,j:max(i,j)<m)]:
        v=[z["raw"]-z["sort"]for z in g if test(z["raw"],z["sort"])]
        x[label]=len(v)
        x[label+"_miss_delta"]=sum(v)
    assert x["gain"]-x["loss"]==x["sort_all"]-x["raw_all"]
    assert sum(x[s+"_miss_delta"]for s in ("gain","loss","neither"))==x["broken"]-x["rescued"]==x["raw"]-x["sort"]
    def put(name,vals,d):
        lo,hi=interval(vals)if min(vals)!=max(vals)else (vals[0],vals[0])
        x[name],x[name+"_lo"],x[name+"_hi"]=[round(v/d,8)for v in (mean(vals),lo,hi)]
    for name,d in [("single",m),("joint",1)]:
        vals=[z["sort"]-z["raw"]if d==m else int(z["sort"]==m)-int(z["raw"]==m)for z in g]
        put(name,vals,d)
        by=defaultdict(list)
        for z,v in zip(g,vals):
            by[z["page"]].append(v)
        if len(by)<n:
            put(name+"_page",[mean(v)for _,v in sorted(by.items())],d)
        else:
            for a in ("","_lo","_hi"):
                x[name+"_page"+a]=x[name+a]
    return x


def curves(g,keys):
    n=len(g)
    m=keys["m"]
    output=[dict(**keys,tables=n,allowed=i,drawn=i+1)for i in range(m)]
    for method in ("raw","sort"):
        counts=Counter(z[method]for z in g)
        area=0
        for i,v in enumerate(output):
            passed=sum(c for w,c in counts.items()if m-w<=i)
            area+=passed
            exact=sum(c*comb(w,i+1)for w,c in counts.items())
            v[method+"_pass"]=passed
            v[method+"_sample"]=round(exact/(n*comb(m,i+1)),9)
            if i==0:
                assert exact==sum(z[method]for z in g)
            if i==m-1:
                assert exact==output[0][method+"_pass"]
        assert area==sum(z[method]for z in g)
    return output


def limits():
    for m in (4,8,12,14):
        for i in range(m+1):
            y=curves([dict(raw=i,sort=m-i)],dict(m=m))
            for j,v in enumerate(y,1):
                assert sum(max(s)<i for s in combinations(range(m),j))==comb(i,j)
                assert v["raw_pass"]==(m-i<j)and v["sort_pass"]==(i<j)


def summarize(data,split,kind,r):
    for view in ("all","compact","clean","strict"):
        g=[z for z in data if view=="all"or z[view]]
        if g:
            keys=dict(split=split,design=kind,reader=r,view=view,m=g[0]["m"])
            x=rates(g,keys)
            if view=="all":
                print(split,kind,r,*(x[k]for k in "tables pages single single_lo single_hi joint joint_lo joint_hi".split()),flush=True)
            yield x,curves(g,keys)


if __name__=="__main__":
    limits()
    a,b=[],[]
    for s in ("test","dev","archive"):
        for flip in (False,True):
            name="reversal"if flip else "native"if s=="archive"else "swap"
            for r in ("wiki","sqa","tapex"):
                data=list(archive(r,flip)if s=="archive"else lookup(s,r,flip))
                for row,curve in summarize(data,s,name,r):
                    a.append(row)
                    b.extend(curve)
    write_csv(OUT/"marginal.csv",a)
    write_csv(OUT/"curves.csv",b)
