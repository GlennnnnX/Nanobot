"""Read-only SQL on temporary copies. Each intervention changes one table, then rolls back."""
from collections import Counter, defaultdict
from contextlib import contextmanager, closing
from hashlib import sha1, sha256
from tempfile import TemporaryDirectory
import math
import re
import shutil
import sqlite3

from .census import INPUT, FILES, items, supports, write

def verify(path):
    meta = FILES[path.name]
    n = path.stat().st_size
    assert n == meta["size"] and n <= 512 << 20
    checks = {"spec_sha1": sha1(b"blob %d\0" % n), "arcs_sha256": sha256()}
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            for h in checks.values():
                h.update(chunk)
    for k, h in checks.items():
        if k in meta:
            assert h.hexdigest() == meta[k]

@contextmanager
def copy_of(name):
    src = INPUT / (name + ".sqlite")
    verify(src)
    with TemporaryDirectory() as d:
        path = shutil.copyfile(src, d + "/db.sqlite")
        with closing(sqlite3.connect(path, cached_statements=0)) as db:
            db.executescript("""PRAGMA trusted_schema=OFF; PRAGMA foreign_keys=OFF;
                PRAGMA cache_size=-32768; PRAGMA synchronous=OFF;""")
            db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
            assert not db.execute("""SELECT 1 FROM sqlite_schema WHERE type IN ('view','trigger')
                OR upper(sql) LIKE '%VIRTUAL TABLE%' OR upper(sql) LIKE '%WITHOUT ROWID%'""").fetchone()
            for cat, n in ((sqlite3.SQLITE_LIMIT_LENGTH, 1000000), (sqlite3.SQLITE_LIMIT_COLUMN, 140),
                           (sqlite3.SQLITE_LIMIT_VDBE_OP, 50000), (sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 100),
                           (sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 64)):
                db.setlimit(cat, n)
            yield db

def quoted(s):
    return '"' + s.replace('"', '""') + '"'

def foreign(db):
    try:
        row = db.execute("PRAGMA foreign_key_check").fetchone()
        return "broken" if row else "clean"
    except sqlite3.Error:
        return "untestable"

def stable(db, sql, params, names):
    if len(sql) > 20000 or re.search(r"(?i)\b(rowid|oid|_rowid_|current_time|current_date|current_timestamp)\b", sql):
        return "excluded", None
    funcs = {"abs", "avg", "count", "sum", "min", "max", "coalesce", "ifnull",
             "round", "nullif", "like", "row_number", "dense_rank", "rank", "date", "strftime"}
    if re.search(r"(?i)\b(now|localtime|utc)\b|\bdate\s*\(\s*\)|\bstrftime\s*\([^,()]*\)", sql):
        return "clock", None
    def guard(op, obj, col, base, view):
        if op == sqlite3.SQLITE_SELECT or op == sqlite3.SQLITE_FUNCTION and col in funcs:
            return sqlite3.SQLITE_OK
        if op == sqlite3.SQLITE_READ and obj.lower() in names and base in ("main", None):
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY
    a = None
    for flag in ("OFF", "ON"):
        db.execute("PRAGMA reverse_unordered_selects=" + flag)
        db.execute("PRAGMA query_only=ON")
        db.set_authorizer(guard)
        db.set_progress_handler(lambda: 1, 48000000)
        try:
            rows = db.execute(sql, params).fetchmany(20001)
            if len(rows) > 20000:
                return "rows", None
            if any(type(x) is float and not math.isfinite(x) for r in rows for x in r):
                return "nonfinite", None
            bag = Counter(rows)
            if a is not None and a != bag:
                return "order", None
            a = bag
        except (sqlite3.Error, ValueError, TypeError, OverflowError) as e:
            return "budget" if "interrupted" in str(e) else "sql", None
        finally:
            db.set_authorizer(None)
            db.set_progress_handler(None, 0)
            db.execute("PRAGMA query_only=OFF")
            db.execute("PRAGMA reverse_unordered_selects=OFF")
    return "ok", a

def rounded(bag):
    return Counter(tuple(round(t, 6) if type(t) is float else t for t in r)
                   for r in bag.elements())

def selected():
    panels = defaultdict(dict)
    for r, choices in sorted(items(), key=lambda x: x[0]["id"]):
        name = r["db"]
        if FILES[name + ".sqlite"]["size"] <= 512 << 20:
            sets = supports(choices)
            if len(set(sets)) > 1:
                panels[name].setdefault(r["question_set"], (r, choices, sets))
    return panels

def experiment(db, tasks, *, compare=False):
    names = {r[0].lower() for r in db.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    foreign_tables = {t for t in names if db.execute("PRAGMA foreign_key_list(" + quoted(t) + ")").fetchone()}
    fk = foreign(db)
    base = {}
    def evaluate(t, arm, total, deleted, applicable):
        health = fk if not t else foreign(db)
        for r, choices, sets in applicable:
            uid = r["id"]
            if t and uid not in base:
                continue
            outcomes = [stable(db, q, p, s) for (_, q, p), s in zip(choices, sets)]
            status = next((z for z, _ in outcomes if z != "ok"), "ok")
            tags = {}
            if compare and not t:
                tags = dict(bags="", rounded="")
                if status == "ok":
                    tags = dict(bags=len({frozenset(b.items()) for _, b in outcomes}),
                                rounded=len({frozenset(rounded(b).items()) for _, b in outcomes}))
            elif compare:
                tags = dict(bags="", rounded="")
            if not t and status == "ok":
                base[uid] = [b for _, b in outcomes]
            for i, ((key, q, _), s, (z, b)) in enumerate(zip(choices, sets, outcomes)):
                exact = separated = ""
                if status == "ok":
                    old = base[uid][i]
                    exact = int(b != old)
                    assert not exact or t in s
                    separated = int(exact and rounded(b) != rounded(old))
                yield dict(group=r["group"], id=uid, db=r["db"], reading=key,
                           limit=int(bool(re.search(r"\b(limit|offset)\b", q, re.I))),
                           table=t, arm=arm, total=total, deleted=deleted, fk_tables=len(foreign_tables),
                           base_fk=fk, test_fk=health, reading_status=z, status=status,
                           changed=exact, separated=separated, **tags)
    yield from evaluate("", "base", "", "", tasks)
    for t in sorted({s for _, _, sets in tasks for a in sets for s in a}):
        relevant = [x for x in tasks if x[0]["id"] in base and any(t in s for s in x[2])]
        if not relevant:
            continue
        assert t in names
        tab = quoted(t)
        assert not {r[1].lower() for r in db.execute("PRAGMA table_info(" + tab + ")")} & {"rowid","oid","_rowid_"}
        total = db.execute("SELECT count(*) FROM " + tab).fetchone()[0]
        for arm, cond in (("even", "rowid & 1 = 0"), ("odd", "rowid & 1 = 1"), ("all", "1")):
            db.execute("SAVEPOINT edit")
            try:
                deleted = db.execute("DELETE FROM " + tab + " WHERE " + cond).rowcount
                if deleted and (deleted < total or arm == "all"):
                    yield from evaluate(t, arm, total, deleted, relevant)
            finally:
                db.execute("ROLLBACK TO edit")
                db.execute("RELEASE edit")
            assert db.execute("SELECT count(*) FROM " + tab).fetchone()[0] == total

if __name__ == "__main__":
    assert __debug__ and sqlite3.sqlite_version == "3.53.1"
    rows = []
    for name, tasks in sorted(selected().items()):
        print(name, len(tasks), flush=True)
        with copy_of(name) as db:
            rows.extend(experiment(db, list(tasks.values())))
    write("deletions", rows)
    print("Finished", len(rows))
