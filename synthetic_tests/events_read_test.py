"""Notifications' read state (slice 10, hrp/events.py, POST /api/events/read), on made-up records only.

Checks:
- the unread count (GET /api/events/count) and the list (GET /api/events: newest first, 50 a page, `more` and `total`, `before` for the
  next page, each row's company code);
- a row clicked marks that row alone; Mark all marks every one and gives back the marks before and after; Undo (restore with if_now)
  puts them back, and is refused, changing nothing, when the marks moved since (another tab marked one);
- read state is per reader (the Windows user until sign-in): another reader still has every row unread;
- marking read writes no audit trail entry, no activity line and no row in the trail (the marker is kept out of it);
- what isn't a list of ids, or a marker, is refused with nothing changed;
- opening the list marks nothing.

Run: .venv\\Scripts\\python -m synthetic_tests.events_read_test
"""
import json
import os
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-events-read-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import audit, config, db, events  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "WPL", "name": "Wren Pell Sdn Bhd", "accounts": [{"label": "Pell current", "bank": "Sample Bank", "number": "000-7"}]},
    {"code": "WPM", "name": "Wren Pell Marine Sdn Bhd", "accounts": [{"label": "Marine current", "bank": "Sample Bank", "number": "000-8"}]},
]}), encoding="utf-8")
db.init()

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail:
            print("     " + str(detail)[:700])


client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(method, path, **kw):
    return getattr(client, method)(BASE + path, headers=H, **kw)


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:400])
    return r.get_json()


def q(sql, args=()):
    with db.connect() as c:
        return [dict(r) for r in c.execute(sql, args)]


WPL, WPM = (q("SELECT id FROM entities WHERE code = ?", (c,))[0]["id"] for c in ("WPL", "WPM"))

# 57 made-up events, through the writer the routes use, one entry each (as each action writes its own)
for i in range(57):
    with db.connect() as c:
        c.arm("user", "POST /api/test-events", route="/api/test-events")
        events.raise_(c, "sql_listing", WPL if i % 2 else WPM, go={"view": "sql", "entity_id": WPL if i % 2 else WPM, "month": "2026-10"},
                      code="WPL" if i % 2 else "WPM", added=events.counted(i, "entry", "entries"), linked="0")
IDS = [r["id"] for r in q("SELECT id FROM events ORDER BY id")]
count = lambda: j("get", "/api/events/count")["unread"]  # noqa: E731
trail = lambda: (q("SELECT COUNT(*) AS n FROM audit_tx")[0]["n"], q("SELECT COUNT(*) AS n FROM activity")[0]["n"], q("SELECT COUNT(*) AS n FROM audit_row")[0]["n"])  # noqa: E731

check("57 events, none read: the count is 57", count() == 57)
page1 = j("get", "/api/events")
check("the list gives the newest 50 first, with more and the total", [r["id"] for r in page1["rows"]] == IDS[::-1][:50] and page1["more"] is True
      and page1["total"] == 57 and page1["unread"] == 57 and all(r["unread"] for r in page1["rows"]), (len(page1["rows"]), page1["more"], page1["total"]))
check("...each row names its company by its code, with its words, tone, glyph and where it opens",
      {r["entity"] for r in page1["rows"]} == {"WPL", "WPM"} and all(r["title"] == "SQL listing imported" and r["tone"] == "ok" and r["glyph"] == "database"
                                                                   and r["go"]["view"] == "sql" for r in page1["rows"]))
page2 = j("get", f"/api/events?before={page1['rows'][-1]['id']}")
check("...and before= gives the next ones, the last page without more", [r["id"] for r in page2["rows"]] == IDS[::-1][50:] and page2["more"] is False)
check("opening the list marks nothing", count() == 57 and not q("SELECT * FROM event_reads"))

t0 = trail()
r = j("post", "/api/events/read", json={"ids": [IDS[10]]})
check("a row clicked marks that row alone", r["unread"] == 56 and count() == 56
      and [x["id"] for x in j("get", "/api/events")["rows"] if not x["unread"]] == [IDS[10]])
check("...with no audit trail entry, no activity line and no row in the trail", trail() == t0, (t0, trail()))
j("post", "/api/events/read", json={"ids": [IDS[0], IDS[1], IDS[2]]})
m = q("SELECT * FROM event_reads")[0]
check("rows read from the oldest on move the marker on, so its list of ids stays short",
      m["upto"] == IDS[2] and json.loads(m["ids"]) == [IDS[10]] and count() == 53, m)

# another reader
keep = audit._WHO
audit._WHO = ("someone-else", keep[1])
check("read state is per reader: another Windows user still has every row unread", count() == 57)
audit._WHO = keep
check("...and the first reader's marks are as they were", count() == 53)

t0 = trail()
allr = j("post", "/api/events/read", json={"all": True})
check("Mark all: none unread, and the marks before and after given back for Undo",
      allr["unread"] == 0 and count() == 0 and allr["was"] == {"upto": IDS[2], "ids": [IDS[10]], "trail_seen": None}
      and allr["now"] == {"upto": IDS[-1], "ids": [], "trail_seen": None}, allr)
check("...with no audit trail entry, no activity line and no row in the trail", trail() == t0)
und = j("post", "/api/events/read", json={"restore": allr["was"], "if_now": allr["now"]})
check("Undo puts the marks back as they were", und["restored"] is True and und["unread"] == 53 and count() == 53)
again = j("post", "/api/events/read", json={"all": True})
j("post", "/api/events/read", json={"ids": [IDS[5]]})  # nothing changes: already read
with db.connect() as c:
    c.arm("user", "POST /api/test-events", route="/api/test-events")
    events.raise_(c, "audit_check", None, go={"view": "trail"}, entries="9 entries")
NEW = q("SELECT MAX(id) AS m FROM events")[0]["m"]
j("post", "/api/events/read", json={"ids": [NEW]})  # another tab reads the new one: the marks moved since Mark all
before = q("SELECT * FROM event_reads")
r = call("post", "/api/events/read", json={"restore": again["was"], "if_now": again["now"]})
check("Undo after the marks moved since is refused, and changes nothing",
      r.status_code == 409 and "marked read since" in r.get_json()["error"] and q("SELECT * FROM event_reads") == before and count() == 0, (r.status_code, r.get_json()))

for body in ({}, {"ids": []}, {"ids": "1"}, {"ids": [True]}, {"ids": [1.5]}, {"ids": list(range(501))}, {"restore": {"upto": "x"}, "if_now": {}},
             {"restore": {"upto": 1, "ids": ["a"], "trail_seen": None}, "if_now": {"upto": 1, "ids": [], "trail_seen": None}}):
    before = q("SELECT * FROM event_reads")
    r = call("post", "/api/events/read", json=body)
    check(f"refused, nothing changed: {json.dumps(body)[:60]}", r.status_code == 400 and q("SELECT * FROM event_reads") == before, (r.status_code, r.data[:200]))
r = call("post", "/api/events/read", json={"ids": [10 ** 9]})
check("an id no event has is not kept: it can't mark a later event read in advance",
      r.status_code == 200 and count() == 0 and 10 ** 9 not in json.loads(q("SELECT ids FROM event_reads")[0]["ids"]))

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "events_read_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
