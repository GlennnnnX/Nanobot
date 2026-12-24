"""Private administration on files created by check.py --out. Never runs solver code."""
from argparse import ArgumentParser
from pathlib import Path
import json,sys

HERE=Path(__file__).resolve().parent
def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("work",type=Path)
    sub=p.add_subparsers(dest="action",required=True)
    sub.add_parser("rounding")
    sub.add_parser("slices")
    sub.add_parser("practice").add_argument("id")
    access=sub.add_parser("access")
    access.add_argument("mode",choices=("cards","quick","full"))
    logs=sub.add_parser("selection")
    logs.add_argument("track",choices=("core","policy"))
    logs.add_argument("log",type=Path)
    build=sub.add_parser("prepare")
    build.add_argument("home",type=Path)
    build.add_argument("--seed",type=int)
    issue=sub.add_parser("issue")
    issue.add_argument("home",type=Path)
    issue.add_argument("ticket")
    grade=sub.add_parser("grade")
    grade.add_argument("home",type=Path)
    grade.add_argument("log",type=Path)
    a=p.parse_args()
    if not __debug__ or sys.version_info[:2]!=(3,11):p.error("use unoptimized CPython 3.11")
    root=a.work.resolve()
    cov=root/"coverage"
    paths=[root/"5.0/controller",cov,cov/"classic/universe",cov/"switch",HERE]
    if not all(d.is_dir()for d in paths):p.error("stage the evaluator using check.py --out first")
    sys.path[:0]=[str(d)for d in paths]
    if a.action=="selection":
        import wire_grade
        print(json.dumps(wire_grade.grade(a.track,a.log),indent=2))
    elif a.action=="practice":
        from classic.t4 import dispatch
        from rounding import NOTE
        (_,packet),=dispatch.tasks(root/"5.0/practice","practice",{a.id})
        packet["guide"]+="\n\n"+NOTE
        print(dispatch.encode(packet).decode())
    elif a.action=="rounding":
        import rounding
        rounding.check()
    elif a.action=="slices":
        import csv,slices
        rows=slices.check(HERE/"cards.jsonl")
        with (HERE/"slices.csv").open() as f:assert rows==list(csv.DictReader(f))
    elif a.action=="access":
        import access_check
        access_check.check(a.mode,HERE/"cards.jsonl")
    else:
        import fresh
        if a.action=="prepare":fresh.prepare(a.home,a.seed)
        elif a.action=="issue":print(fresh.dump(fresh.issue(a.home,a.ticket)))
        else:print(json.dumps(fresh.score(a.home,a.log),indent=2))

if __name__=="__main__":main()
