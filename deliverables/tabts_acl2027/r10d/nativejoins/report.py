"""Check certificate coverage and summarize both successive screens without record values."""
from collections import Counter,defaultdict
from statistics import mean,median
from .followup import load
from .check import OUT,save


def prog(r):return (r["db"],r["sql"])
def link(r):return (*prog(r),r["parent"],r["pk"])
def pair(k):return (k[0],k[2])

def main():
    inventory=load("inventory")
    text=defaultdict(set)
    dated=set()
    limited=set()
    for r in inventory:
        text[prog(r)].add(int(r["id"]))
        if int(r["calendar"]):dated.add(int(r["id"]))
        if int(r["limit"]):limited.add(prog(r))
    assert sum(map(len,text.values()))==7000 and len(text)==3981
    print("All utterances",Counter(v["status"]for v in inventory))
    print("All programs",Counter(v["status"]for v in load("star-screen")))
    print("Healthy databases",len({v["db"]for v in inventory if v["health"]=="ok"}))
    table=[]
    def row(screen,test,chosen):
        keys=set(chosen)
        programs={k[:2]for k in keys}
        q={i for k in programs for i in text[k]}
        table.append(dict(screen=screen,test=test,links=len(keys),db=len({k[0]for k in keys}),
              programs=len(programs),questions=len(q),question_links=sum(len(text[k[:2]])for k in keys),
              calendar=len(dated&q)))
    def matched(test,a,b):
        common={pair(k)for k in a}&{pair(k)for k in b}
        row(test,"matched_change",[k for k in a if pair(k)in common])
        row(test,"matched_control",[k for k in b if pair(k)in common])
    by_type=defaultdict(set)
    for r in load("alternatives"):
        if r["reduced"]!="ok":continue
        kind="extra"
        if r["health"]=="ok" and int(r["declared"])and int(r["decl_unique"]):
            kind="limited"if int(r["limited"])else"substitution"if int(r["substitution"])else"strict"
        by_type[kind].add(link(r))
    edits=defaultdict(dict)
    for r in load("effects"):
        edits[r["seed"],r["edit"]][link(r)]=r
    rotate={k for k,r in edits["9437","rotate"].items()if int(r["changed"])and k[:2]not in limited}
    for screen in ("strict","substitution","limited","extra"):
        keys=by_type[screen]
        row(screen,"eligible",keys)
        for trial,attempt in sorted(edits.items()):
            if trial[1]=="rotate":continue
            ids=keys&attempt.keys()
            changed={k for k in ids if int(attempt[k]["changed"])}
            both={k for k in changed if min(int(attempt[k][n])for n in ("old","new"))>0}
            code="_".join(trial)
            row(screen,code,changed)
            row(screen,code+"_both_nonempty",both)
            row(screen,code+"_failed",{k for k in keys if k not in attempt or attempt[k]["status"]!="ok"})
            if screen=="strict"and trial==("9403","fifth"):
                assert not keys&rotate
                matched(screen,changed,rotate)
    sensitivity=[]
    raw=defaultdict(list)
    for v in load("single"):raw[link(v)].append(v)
    assert raw.keys()==by_type["strict"]
    for k,obs in sorted(raw.items()):
        single=[v for v in obs if v["edit"]!="all"]
        all_keys,=[v for v in obs if v["edit"]=="all"]
        assert int(all_keys["changed"])and all(v["status"]=="ok" for v in obs)
        assert sorted(int(v["edit"])for v in single)==list(range(int(all_keys["n"])))
        num=sum(int(v["changed"])for v in single)
        assert num
        sensitivity.append(dict(db=k[0],sql=k[1],parent=k[2],pk=k[3],keys=len(single),
              changed=num,fraction=num/len(single),all_keys=int(all_keys["changed"])))
    print("Single-key response, unweighted across programs",*[round(f(v["fraction"]for v in sensitivity),5)for f in (mean,median)])
    save(OUT/"sensitivity.csv",sensitivity)
    valid=defaultdict(set)
    for v in load("star-attempts"):
        if v["status"]=="different":valid[prog(v)].add(v["target"])
    extra=defaultdict(set)
    for v in load("additional"):extra[prog(v)].add(v["target"])
    final=load("final")
    orig={(*prog(v),v["uncovered"]):v for v in load("star-labels")}
    assert len(orig)==len(final)==274
    for v in final:
        k=prog(v)
        u=v["uncovered"]
        a,b=[set(v[t].split())for t in ("complete","relaxed")]
        before=orig[*k,u]
        assert int(before["certified"])==int(set(before["relaxed"].split())<=valid[k])
        if int(v["constant"]):
            assert not a|b and extra[k]=={""}
        else:
            assert b==a|{u}and b<=valid[k]|extra[k] and a
        assert int(v["change"])==int(a!=b) and len(b)<=int(v["named"])
    for scope in ("bag","no_order"):
        data={(*prog(v),v["uncovered"]):v for v in final if scope=="bag"or not int(v["ordered"])}
        changed={k for k,v in data.items()if int(v["change"])}
        same=data.keys()-changed
        row(scope,"all",data)
        row(scope,"initial", [k for k,v in data.items()if int(v["certified"])])
        row(scope,"changed",changed)
        row(scope,"same",same)
        row(scope,"empty_constant",[k for k,v in data.items()if int(v["constant"])])
        matched(scope,changed,same)
        for tag in ("complete","relaxed"):
            row(scope,"all_named_"+tag,[k for k,v in data.items()if len(v[tag].split())==int(v["named"])])
    save(OUT/"counts.csv",table)
    for v in table:
        if v["screen"]in ("bag","no_order","strict")and not v["test"].endswith("_failed"):print(*v.values())

if __name__=="__main__":main()
