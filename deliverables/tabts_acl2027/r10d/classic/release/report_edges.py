"""Boundary cases requested after an independent reading of the public instructions."""
from datetime import date
from .corners import plant,posts,site,projection
from .compare import order,result
from .questions import parse
from .revision import records
from .rational import Reader
from .support import project,solve
from ..t3.contract import check
import duckdb

def racing(calendar,drivers,grid=False):
    data=dict(races=[],results=[],qualifying=[],constructors=[(5,"Team")],
              drivers=[(i,"Driver",str(i))for i in range(1,drivers+1)])
    for j,(day,n,value) in enumerate(calendar,1):
        data["races"].append((j,day,day.year))
        for k in range(1,n+1):
            data["results"].append((j,k,5,0.,value,k))
            if grid and k<=3:data["qualifying"].append((j,k,5,4-k))
    return data

def fixtures():
    # Use otherwise identical inputs on the two sides of each target count minimum.
    for i,n in (("q311",3),("q312",4)):
        for m in (n-1,n):
            days=[(date(y,7,1),c,v)for y,c,v in [(2010,n,20),(2011,m,12),(2012,n,30)]]
            want=[dict(segment="Team",target_month="2011-07",actual=12,imputed=25,absolute_error=13,donor_n=2)]
            yield i,"short"if m<n else "minimum",racing(days,n),want if m==n else []
    for i,y,m,n,t in (("q393",2014,1,8,"comments"),("q394",2017,2,8,"votes"),("q395",2017,1,4,"answers")):
        for short in (True,False):
            db=posts({(y-1,m):1,(y+1,m):3,(y,m):4},t,n)
            if short:
                db["questions"].pop()
                db[t]=db[t][:-4]
            want=[dict(segment="lab",target_month=f"{y}-{m:02}",actual=4,imputed=2,absolute_error=2,donor_n=2)]
            yield i,"short"if short else "minimum",db,[]if short else want
    for n in (4,5,6):
        db=site({(2016,k):1 if k%2 else 3 for k in range(1,8)},"electricity",observed=range(1,n+1))
        same=[dict(segment="School",month_n=n,slope=2,intercept=1,r2=1)]
        lag=[dict(segment="School",pair_n=n,slope=-2,intercept=3,r2=1)]
        yield "q201","same "+str(n),db,same if n>=6 else []
        yield "q206","lag "+str(n),db,lag if n>=5 else []
    z={8:10,9:10,10:40}
    yield "q187","no training month",plant(z),[]
    yield "q187","one training month",plant({1:5,**z}),[
        dict(segment="Mill",window_end="2015-10",rolling_mean=20,threshold=5,excess=15)]
    # Six months, four results each, only three with a qualifying record.
    db=racing([(date(2010,j,1),4,10)for j in range(1,7)],4,True)
    rows=[dict(segment="Team",month=f"2010-{m:02}",n=3,typical_n=3,coverage_ratio=1)for m in range(1,4)]
    for label in ("ascending positions","reversed positions"):
        yield "q285",label,db,rows
        yield "q286",label,db,rows
        db["results"]=[(*r,5-p)for *r,p in db["results"]]

def validate():
    tasks={q["id"]:(q,r,s)for q,r,s in records()}
    with duckdb.connect(config={"threads":1,"enable_external_access":False})as con:
        for i,label,db,expected in fixtures():
            q,r,s=tasks[i]
            spec=parse(q)
            check(spec.src,db)
            for rev in (False,True):
                projection(con,spec.src,db,rev)
                src={k:v[::-1]for k,v in db.items()}if rev else db
                full=order(r,Reader(src).solve(spec))
                reduced=order(r,solve(q,project(q,src)))
                assert full==reduced==expected,(i,label,full,reduced,expected)
                assert result(con,r,r["sql"])==result(con,r,s["sql"])==expected,(i,label)
            yield i,label

if __name__=="__main__":print(len(list(validate())),"report boundary tests")
