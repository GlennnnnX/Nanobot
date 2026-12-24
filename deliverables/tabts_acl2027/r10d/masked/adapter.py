"""Schema-only serialization of a visible projection. No hidden data or prompt parameter."""
from datetime import date,datetime,timedelta
from classic.t3.contract import check,SCHEMA

def fill(src,visible):
    d={t:visible.get(t,[])for t in SCHEMA[src]}
    def ids(t,col=0):
        return {r[col]for r in d[t]}
    if src=="azure-pdm"and "machines"not in visible:
        keys=set().union(*(ids(t,1) for t in ("telemetry","errors","failures","maintenance")))
        d["machines"]=[(i,"Masked")for i in sorted(keys)]
    if src=="bdg2"and "buildings"not in visible:
        d["buildings"]=[(i,0,"Unknown")for i in sorted(ids("meter_readings_benchmark",1))]
    if src=="rel-event"and "events"not in visible:
        d["events"]=[(i,0,"Unknown",datetime(1970,1,1))for i in sorted(ids("event_attendees")|ids("event_interest"))]
    if src=="rel-stack"and "questions"not in visible:
        d["questions"]=[(i,datetime(1970,1,1),0,"")for i in sorted(ids("answers")|ids("comments")|ids("votes"))]
    if src=="rel-f1":
        if "results"not in visible:
            d["results"]=[(r,i,c,0.,0,p)for r,i,c,p in d["qualifying"]]
        if "races"not in visible:
            for j,r in enumerate(sorted(ids("results"))):
                day=date(1900,1,1)+timedelta(days=j)
                d["races"].append((r,day,day.year))
        if "drivers"not in visible:d["drivers"]=[(i,"Masked",str(i))for i in sorted(ids("results",1))]
        if "constructors"not in visible:d["constructors"]=[(i,"Masked"+str(i))for i in sorted(ids("results",2))]
    if src=="rel-hm":
        if "customers"not in visible:
            d["customers"]=[(i,"Unknown","Off")for i in sorted(ids("transactions",1))]
        dims=("product_taxonomy","merchandising","appearance")
        if "articles"not in visible:
            codes=tuple(min(ids(t),default=0)for t in dims)
            d["articles"]=[(i,*codes)for i in sorted(ids("transactions",2))]
        for j,t in enumerate(dims,1):
            if t not in visible:d[t]=[(i,"Masked")for i in sorted(ids("articles",j))]
    assert all(d[t]is x for t,x in visible.items())
    check(src,d)
    return d
