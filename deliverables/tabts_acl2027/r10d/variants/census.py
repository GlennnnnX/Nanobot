"""Physical input sets for every published reading. No reference rows are exported."""
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import csv
import json

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "work.nosync/variants"
OUT = ROOT / "results/variants"
FILES = json.loads(Path(__file__).with_name("files.json").read_text())
SOURCES = {
    "spec": "3d9720e3153369939ffcaa62744596f8a8b812b51594df2e05ec00e71c98b4df",
    "arcs": "925e477c7b053f12749b9227d5e8ea9bec9435cf68dc958259107f106a168919",
}

def digest(v):
    return sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()

def write(name, rows):
    OUT.mkdir(exist_ok=True, parents=True)
    with (OUT / (name + ".csv")).open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

def items():
    seen = set()
    for name, expected in SOURCES.items():
        raw = (INPUT / (name + ".jsonl")).read_bytes()
        assert sha256(raw).hexdigest() == expected
        for line in raw.splitlines():
            row = json.loads(line)
            if name == "spec":
                key, db = row["id"], row["database"]
                body = row["requests"]["open"]
                group = "accepted" if row["accepted"] else "rejected"
                choices = [(k, row["sql"][k], {}) for k in ("A", "B")]
            else:
                key, db, body = row["qid"], row["db"], row["question"]
                choices = [(q["id"], q["query"], json.loads(q["parameter_values"]))
                           for q in row["gold_queries"]]
                group = "arcs"
            assert (name, key) not in seen and db + ".sqlite" in FILES
            seen.add((name, key))
            distinct = {digest([sql, bindings]): (i, sql, bindings)
                        for i, sql, bindings in choices}
            signature = digest([db, sorted(distinct)])
            yield dict(source=name, group=group, id=key, db=db, n=len(choices),
                       distinct=len(distinct), program_set=signature,
                       question_set=digest([body, signature])), tuple(distinct.values())

@lru_cache(None)
def tables(sql):
    roots = [x for x in sqlglot.parse(sql, read="sqlite") if x is not None]
    if len(roots) != 1 or not isinstance(roots[0], exp.Query):
        raise ValueError("unsupported")
    names = set()
    for scope in traverse_scope(roots[0]):
        for t in scope.sources.values():
            if isinstance(t, exp.Table):
                if isinstance(t.this, exp.Anonymous) and t.this.name.lower() == "json_each":
                    continue  # SQLite expansion of JSON input, no independent file.
                if t.db or t.catalog or not isinstance(t.this, exp.Identifier):
                    raise ValueError("qualified")
                names.add(t.name.lower())
    if not names:
        raise ValueError("no physical source")
    return frozenset(names)

def supports(choices):
    return tuple(tables(q) for _, q, _ in choices)

def inventory():
    rows, queries = [], []
    for item, choices in items():
        status = "ok"
        try:
            sets = supports(choices)
        except (ValueError, sqlglot.errors.SqlglotError) as e:
            status = type(e).__name__
            sets = ()
        union = frozenset().union(*sets)
        max_size = max(map(len, sets), default=0)
        rows.append(dict(**item, status=status, supports=len(set(sets)),
                         union=len(union), largest=max_size, varies=int(len(set(sets)) > 1),
                         larger=int(len(union) > max_size),
                         in_budget=int(FILES[item["db"]+".sqlite"]["size"] <= 512 << 20)))
        for (cid, _, _), s in zip(choices, sets):
            queries.append(dict(source=item["source"], id=item["id"], reading=cid,
                                tables="|".join(sorted(s))))
    write("inventory", rows)
    write("supports", queries)
    for group in ("accepted", "rejected", "arcs"):
        tmp = [v for v in rows if v["group"] == group]
        print(group, len(tmp), Counter(v["status"] for v in tmp))
        for key in ("id", "question_set", "program_set"):
            eligible = {v[key]: v for v in tmp if v["distinct"] >= 2}
            print(key, len(eligible), *[sum(r[k] for r in eligible.values())
                                         for k in ("varies", "larger")])
        print(Counter(v["db"] for v in tmp if v["varies"]))
    return rows

if __name__ == "__main__":
    inventory()
