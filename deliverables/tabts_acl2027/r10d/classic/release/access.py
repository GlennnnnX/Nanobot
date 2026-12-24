"""Trace a constructive selection from the public 5.0 text. No task ID, SQL or lookup of labels."""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from statistics import fmean
import re

from classic.t4.questions import Spec, parse
from classic.t4.reader import answer, contrasts, group, months, temporal
from classic.t4.records import Record
from classic.t4.rational import applies, rolling

FLAGS={"event_contrast","event_rate_shift","event_window_response","event_sensitivity_regression",
       "lagged_cross_correlation","lagged_predictor_regression"}
AXES={"colour group":("appearance","colour_group_name"),"index group":("merchandising","index_group_name"),
      "product group":("product_taxonomy","product_group_name")}
DIRS={"rel-hm":("customers","articles"),"rel-f1":("drivers","constructors")}

def interpret(source,prompt):
    if "\nDashboard guide\n" not in prompt:
        return parse(dict(id="",source=source,prompt=prompt))
    # The first paragraph defines the predicate. The guide mentions even unused parent logs.
    head=prompt.split("\n",1)[0]
    patterns={"a yes response":"yes and positive","two invited":"two invited","a maybe":"maybe without positive",
              "that got an answer":"answered","never got an answer":"voted without answer",
              "two comments":"two comments","two votes":"two votes and answer"}
    predicate,=(v for k,v in patterns.items()if k in head)
    a,b=map(date.fromisoformat,re.findall(r"\d{4}-\d\d-\d\d",prompt))
    return Spec("",source,"coverage_gap_detection",predicate,a,b,None,3,False)

def eligible(s):
    if s.src=="rel-hm" and s.field=="sales channel":return ("customers",)
    return DIRS.get(s.src,())

def derive(s,u,get):
    """All get() calls are decided by the interpretation alone. Fields arrive in canonical bag order."""
    src,x,op=s.src,s.field,s.op
    measure=op not in ("event_rate_shift","coverage_gap_detection")
    event=op in FLAGS
    entity=op=="entity_consistency"
    if u:
        assert u in DIRS[src]
    guard=u if u in eligible(s) else ""
    if src=="azure-pdm":
        names=dict(get("machines","machine_id model","display or group"))
        events=set()
        if event:
            for t in ("errors","failures","maintenance"):
                events.update((i,h.date())for h,i in get(t,"datetime machine_id","incident union"))
        bins=defaultdict(list)
        for h,i,*v in get("telemetry","datetime machine_id"+(" "+x if measure else ""),"machine-day"):
            bins[i,h.date()].append(v[0]if measure else 0)
        for (i,d),v in bins.items():
            yield Record(d,names[i],i,f"{i}|{names[i]}",fmean(v),(i,d)in events)
    elif src=="bdg2":
        sites={b:(g,k)for b,g,*k in get("buildings","building_id primaryspaceusage"+(" site_id"if event else ""),"group and site")}
        weather=defaultdict(list)
        if event:
            for h,i,v in get("weather_hourly","timestamp site_id air_temperature","weather status including missing"):
                weather[i,h.date()].append(Decimal(str(v)))
        flags={k:not 5*len(v)<sum(v)<25*len(v)for k,v in weather.items()}
        bins=defaultdict(list)
        for h,b,state,m,*v in get("meter_readings_benchmark","timestamp building_id cleaning_state meter_type"+(" reading"if measure else ""),"clean meter-day"):
            if state=="cleaned" and m==x:bins[b,h.date()].append(v[0]if measure else 0)
        for (b,d),v in bins.items():
            g,k=sites[b]
            yield Record(d,g,b,f"{b}|{g}",fmean(v),flags.get((k[0],d))if event else None)
    elif src in ("rel-event","rel-stack"):
        special=op=="coverage_gap_detection"
        if src=="rel-event":
            parent=get("events","event_id start_time country","event day and group")
            active=event or x in ("yes and positive","maybe without positive")
            yes={i for i,v in get("event_interest","event_id interested","positive interest")if v}if active else set()
            status=x.split()[0] if x!="two invited"else "invited"
            counts=Counter(i for i,t in get("event_attendees","event_id status","status count")if t==status)if measure or special else Counter()
            for i,h,g in parent:
                if special and not (counts[i]>=(2 if x=="two invited"else 1) and
                                    (not active or (i in yes)==(x=="yes and positive"))):continue
                yield Record(h.date(),g,0,"",counts[i],i in yes)
        else:
            key=entity or op=="cohort_retention_shift"
            cols="id creation_date"+(" owner_user_id"if key else "")+(""if entity else " tags")
            parent=get("questions",cols,"question date, group or owner")
            logs=set()
            if measure:logs.add(x+"s")
            if event or "answer"in x:logs.add("answers")
            if special and "vote"in x:logs.add("votes")
            if special and "comment"in x:logs.add("comments")
            c={t:Counter(i for i, in get(t,"parent_id"if t=="answers"else "post_id","log count or existence"))for t in sorted(logs)}
            for i,h,*v in parent:
                if special and (("votes"in c and c["votes"][i]<(2 if x.startswith("two")else 1)) or
                   ("comments"in c and c["comments"][i]<2) or
                   ("answers"in c and bool(c["answers"][i])!=(x!="voted without answer"))):continue
                k=v[0]if key else 0
                g=(v[-1].lstrip("<").partition(">")[0]or "untagged")if not entity else ""
                yield Record(h.date(),g,k,str(k),c[x+"s"][i]if measure else 0,not c["answers"][i]if event else False)
    elif src=="rel-hm":
        category=x in AXES
        channel=x=="sales channel"
        status=channel or entity
        customers=articles=None
        if status or event or guard=="customers":
            cols="customer_id"+(" club_member_status"if status else "")+(" fashion_news_frequency"if event else "")
            customers={i:v for i,*v in get("customers",cols,"status, event or membership")}
        if category:
            t,label=AXES[x]
            lookup=dict(get(t,t+"_id "+label,"category label"))
            articles={i:lookup[k]for i,k in get("articles","article_id "+t+"_id","category link")}
        elif guard=="articles":articles={i:None for i, in get("articles","article_id","membership")}
        fields="t_dat"+(" customer_id"if customers is not None else "")+(" article_id"if articles is not None else "")
        fields+=(" price"if measure else "")+(" sales_channel_id"if channel else "")
        for row in get("transactions",fields,"purchase"):
            values=iter(row)
            d=next(values)
            i=next(values)if customers is not None else ""
            a=next(values)if articles is not None else 0
            if guard=="customers" and i not in customers or guard=="articles" and a not in articles:continue
            amount=next(values)if measure else 0
            name=customers[i][0]if status else ""
            group_name=articles[a]if category else f"{next(values)}|{name}"if channel else ""
            yield Record(d,group_name,i,f"{i}|{name}",amount,customers[i][-1]=="Regularly"if event else False)
    else:
        assert src=="rel-f1"
        calendar=dict(get("races","race_id date","race day"))
        if entity:drivers={i:a+" "+b for i,a,b in get("drivers","driver_id forename surname","display")}
        elif guard=="drivers":drivers={i:""for i, in get("drivers","driver_id","membership")}
        if not entity:teams=dict(get("constructors","constructor_id name","group"))
        elif guard=="constructors":teams={i:""for i, in get("constructors","constructor_id","membership")}
        keys="race_id driver_id constructor_id"
        gain=x=="position gain"
        count_grid=gain and op=="coverage_gap_detection"
        if count_grid:rows=get("qualifying",keys,"one result per grid entry")
        else:
            if gain:grid={(a,b,c):p for a,b,c,p in get("qualifying",keys+" position","grid match and rank")}
            columns=keys
            if measure:columns+=" "+{"race points":"points","completed laps":"laps","position gain":"position_order"}[x]
            if event and not gain:columns+=" position_order"
            rows=get("results",columns,"result, measurement or podium")
        for a,b,c,*r in rows:
            if guard=="drivers"and b not in drivers or guard=="constructors"and c not in teams:continue
            if gain and not count_grid and (a,b,c)not in grid:continue
            z=grid[a,b,c]-r[0]if gain and measure else r[0]if measure else 0
            yield Record(calendar[a],""if entity else teams[c],b,drivers[b]if entity else "",z,r[-1]<=3 if event else False)

def plan(s,u=""):
    reads={}
    def get(t,cols,reason):
        assert t not in reads
        reads[t]=dict(columns=cols.split(),use=reason)
        return ()
    assert not list(derive(s,u,get))
    return reads

def dashboard(groups,s):
    ranking=[]
    for g,records in groups.items():
        counts=Counter(r.day.strftime("%Y-%m")for r in records)
        v=sorted(n for n in counts.values()if n>=s.minimum)
        if len(v)<6:continue
        mid=Fraction(v[(len(v)-1)//2]+v[len(v)//2],2)
        ranking.extend((n/mid,g,t,n,mid) for t,n in counts.items()if n>=s.minimum)
    def round4(x):
        return float((Decimal(x.numerator)/Decimal(x.denominator)).quantize(Decimal(".0001"),rounding=ROUND_HALF_UP))
    return [dict(segment=g,month=t,n=n,typical_n=round4(mid),coverage_ratio=round4(r))for r,g,t,n,mid in sorted(ranking)[:3]]

def solve(s,u,projected):
    """No database object. Each input consists of exactly the ordered columns in plan()."""
    remaining=plan(s,u)
    assert projected.keys()==remaining.keys()
    def get(t,cols,reason):
        assert remaining.pop(t)==dict(columns=cols.split(),use=reason)
        return projected[t]
    observations=[r for r in derive(s,u,get)if s.start<=r.day<s.stop]
    assert not remaining
    if applies(s):
        # Reuse exact threshold arithmetic with one surrogate key per retained record.
        pts=s.field=="race points"
        data={"races":[],"constructors":[],"results":[]}
        for j,r in enumerate(observations):
            data["races"].append((j,r.day,r.day.year))
            data["constructors"].append((j,r.segment))
            data["results"].append((j,0,j,r.value if pts else 0,0 if pts else r.value,1))
        return rolling(data,s)
    groups=group(observations,lambda r:r.entity if s.op=="entity_consistency"else r.segment)
    if s.op=="coverage_gap_detection"and s.src in ("rel-event","rel-stack"):return dashboard(groups,s)
    if s.minimum>=20:return answer(contrasts(groups,s),s)
    return answer(((w,dict(segment=g,**a))for g,rows in groups.items()for w,a in temporal(months(rows),s)),s)
