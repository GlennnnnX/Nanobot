"""Do five independently specified denominators require a new directory even with no new facts?"""
from collections import Counter
from .census import items, write, supports
from .panel import copy_of, quoted, stable, rounded

LINKS = {"budget": "link_to_budget", "film": "film_id", "orders": "order_id",
         "drivers": "driverId", "account": "account_id"}

def add(db, parent, child, n):
    table = quoted(parent)
    fields = db.execute("PRAGMA table_info(" + table + ")").fetchall()
    key, = [f[1] for f in fields if f[-1]]
    pk = quoted(key)
    data = list(db.execute("SELECT * FROM " + table + " ORDER BY " + pk + " LIMIT 1").fetchone())
    index = next(i for i, f in enumerate(fields) if f[1] == key)
    start = db.execute("SELECT MAX(" + pk + ") FROM " + table).fetchone()[0]
    assert type(start) in (str, int)
    for i in range(1, n + 1):
        new = "tabts_control_" + str(i) if isinstance(start, str) else start + i
        data[index] = new
        check = "SELECT 1 FROM " + quoted(child) + " WHERE " + quoted(LINKS[parent]) + " = ? LIMIT 1"
        assert db.execute(check, (new,)).fetchone() is None
        db.execute("INSERT INTO " + table + " VALUES(" + ",".join("?" for _ in data) + ")", data)

def zero(db, r, choices, sets):
    a, b = sets
    assert len(a) == 1 and len(b) == 2 and a < b
    parent, = b - a
    child, = a
    broken = Counter(db.execute("PRAGMA foreign_key_check"))
    count = "SELECT count(*) FROM " + quoted(parent)
    total = db.execute(count).fetchone()[0]
    base = {}
    for n in (0, 1, 10, total):
        db.execute("SAVEPOINT edit")
        try:
            if n:
                add(db, parent, child, n)
            fk = Counter(db.execute("PRAGMA foreign_key_check"))
            assert db.execute(count).fetchone()[0] == total + n
            if not broken:
                assert not fk
            for (label, sql, bindings), names in zip(choices, sets):
                status, x = stable(db, sql, bindings, names)
                change = exact = ""
                if not n:
                    base[label] = x
                if status == "ok" and base[label] is not None:
                    exact = int(base[label] != x)
                    change = int(rounded(base[label]) != rounded(x))
                    assert not exact or parent in names
                yield dict(id=r["id"], db=r["db"], parent=parent, child=child,
                           original=total, added=n, reading=label, status=status,
                           base_clean=int(not broken), same_violations=int(fk == broken),
                           additional_violations=sum((fk - broken).values()),
                           changed=exact, separated=change)
        finally:
            db.execute("ROLLBACK TO edit")
            db.execute("RELEASE edit")

if __name__ == "__main__":
    rows = []
    for r, choices in items():
        if r["group"] != "accepted":
            continue
        sets = supports(choices)
        if len(set(sets)) > 1:
            with copy_of(r["db"]) as db:
                rows.extend(zero(db, r, choices, sets))
    assert len(rows) == 5 * 4 * 2
    write("extra", rows)
    for r in rows:
        if r["reading"] == "B" and r["added"]:
            print(*r.values())
