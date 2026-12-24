"""Controller only. Use the controller's existing score functions for ticketed logs."""
from pathlib import Path
import json,sys

from classic.t4 import dispatch,loggrade
from switch import score

def grade(track,path):
    raw=score.records(path)
    if track=="policy":return list(score.report(score.score(score.cases("5.0"),raw)))
    from hashlib import sha256
    routes={sha256(dispatch.encode(p)).hexdigest():i for i,p in dispatch.tasks(dispatch.ROOT,"selection")}
    if track!="core"or len(routes)!=400 or set(raw)!=set(routes):raise ValueError("wrong or incomplete selection log")
    return loggrade.score_log([dict(id=routes[k],raw=r)for k,r in raw.items()],"selection")[0]

if __name__=="__main__":
    if not __debug__:raise SystemExit("enable assertions")
    print(json.dumps(grade(sys.argv[1],Path(sys.argv[2])),indent=2))
