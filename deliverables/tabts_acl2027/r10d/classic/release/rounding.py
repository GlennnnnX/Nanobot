"""Answer-only clarification. Check the historical questions and the size of the difference."""
from decimal import Decimal
from unittest.mock import patch
import json
from classic.grade import grade,read
from classic.t4 import reader
from classic.t4.questions import parse
from domain import original,ROOT

NOTE=("For volatility changes, compute the signed difference (late minus early) before rounding. "
      "Use its unrounded absolute value for ranking. Round early_volatility, late_volatility "
      "and volatility_change separately to four decimal places under the display rule above.\n\n"
      "For a per-event yes, no, invited or maybe attendee count, count attendance rows whose status "
      "equals that literal word. Count repeated entries. In particular, a no count is the number "
      "of explicit no rows. It is zero when there are no rows.")

def check():
    cases={v["id"]:v for v in read(ROOT/"requests.jsonl")if "volatility_change" in v["prompt"]}
    assert len(cases)==20
    old={r["id"]:r for r in read(ROOT/"reference.jsonl")if r["id"]in cases}
    engines={}
    for i,q in cases.items():
        assert "Round volatility values to 4 decimals."in q["prompt"]
        assert "ROUND(CAST(volatility_change AS DECIMAL(30,10)),4)"in old[i]["sql"]
        src=q["source"]
        if src not in engines:engines[src]=reader.Reader(original(src,11))
        with patch.object(reader,"display",lambda x:x):
            raw=engines[src].solve(parse(q))
        assert all(v["volatility_change"]==v["late_volatility"]-v["early_volatility"]for v in raw)
        assert grade(old[i],raw)
        assert grade(old[i],[{k:reader.display(v) for k,v in row.items()}for row in raw])
    panels=[v for p in sorted((ROOT/"panels").glob("*.json"))
            for v in json.loads(p.read_bytes())["points"]if v["id"]in cases]
    def changed(v):
        return float(Decimal(str(v["late_volatility"]))-Decimal(str(v["early_volatility"])))
    def stats(entries):
        rows=bad=0
        failed=[]
        for v in entries:
            answers=[dict(x,volatility_change=changed(x))for x in v["answer"]]
            rows+=len(answers)
            bad+=sum(b!=a for b,a in zip(answers,v["answer"],strict=True))
            if not grade(dict(answer=v["answer"],keys=old[v["id"]]["keys"]),answers):failed.append(v["id"])
        return len(entries),rows,bad,len(failed),len(set(failed))
    practice=stats(list(old.values()))
    stored=stats(panels)
    assert practice==(20,60,8,7,7) and stored==(846,2538,632,482,20)
    print("Questions or evaluations, rows, altered rows, failed answers, affected IDs")
    print("Practice",*practice)
    print("Stored evaluations",*stored)

    by_id={q["id"]:parse(q) for q in read(ROOT/"requests.jsonl") if "per-event no attendee count" in q["prompt"]}
    assert len(by_id)==10 and all(s.field=="no"for s in by_id.values())
    ref={v["id"]:v for v in read(ROOT/"reference.jsonl") if v["id"] in by_id}
    data=original("rel-event",11)
    normal=reader.Reader(data)
    # Substitute the indicator that no affirmative row exists for the count of explicit declines.
    yes={e for e,status in data["event_attendees"] if status=="yes"}
    absent=[(e,"no") for e,*_ in data["events"] if e not in yes]
    other=reader.Reader(dict(data,event_attendees=absent))
    changed=[]
    for k,s in by_id.items():
        assert "FILTER(WHERE status='no')"in ref[k]["sql"] and grade(ref[k],normal.solve(s))
        if not grade(ref[k],other.solve(s)):changed.append(k)
    print("Alternative no-affirmative indicator fails",len(changed),"of",len(by_id),changed)
    assert len(changed)==10
