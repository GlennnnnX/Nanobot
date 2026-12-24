"""Counterexamples and checks for inference from the one-table tests."""
from collections import Counter
from contextlib import closing
import sqlite3
from .bounds import bounds
from .panel import stable, rounded

def check():
    r = [{"a"}, {"b"}]
    assert bounds(r, r)["premium"] == 1
    assert bounds(r, [{"a"}, {"a","b"}])["premium"] == 0
    assert bounds(r, [{"a"}, {"a","b"}])["changes"] == 1
    assert bounds([{"a"},{"a"}], [{"a","b"},{"a","c"}])["changes"] == 0
    assert rounded(Counter([(1.00000001,)])) == rounded(Counter([(1.0,)]))
    with closing(sqlite3.connect(":memory:", cached_statements=0)) as db:
        db.executescript("CREATE TABLE t(k INT); INSERT INTO t VALUES(1),(1),(2);")
        def run(query, args=None):
            return stable(db, query, args or {}, {"t"})
        assert run("SELECT k FROM t WHERE k > :cut", {"cut":0}) == ("ok", Counter([(1,),(1,),(2,)]))
        assert run("SELECT k FROM t LIMIT 1")[0] == "order"
        for stmt in ("DROP TABLE t","SELECT random() FROM t","SELECT * FROM sqlite_schema",
                     "SELECT rowid FROM t", "PRAGMA user_version", "DELETE FROM t"):
            assert run(stmt)[0] != "ok"
        assert run("SELECT COUNT(*) FROM t") == ("ok", Counter([(3,)]))
    print("Panel checks passed")

if __name__ == "__main__":
    check()
