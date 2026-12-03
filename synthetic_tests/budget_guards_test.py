"""The Budget rules and guards of 2026-12-03, on made-up records only, through the real routes. It checks:
  - a month marked as filed locks its stored budget: adding, changing and deleting lines, the bank balance, its date, the
    buffer, the fund requisition, setting it up and deleting it are all refused with words saying how to reopen it, and
    nothing changes; the app's own links (a payment added, a recurring payment added to the month) leave its lines alone;
    the budget's reading says when it was filed; reopened, it can be changed again;
  - History notes each change to the bank balance, its date, the buffer and the fund requisition, with what it was and is
    now, and nothing for a figure sent again unchanged;
  - an empty date is refused and the balance keeps its date;
  - Delete budget removes the month's lines, balance and fund requisition (never a payment), notes it in History, and the
    budget can then be set up again; a page that showed another number of lines than there are now deletes nothing; a
    month with no stored budget has nothing to delete.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_guards_test
"""
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-guards-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8765}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QGA", "name": "Quillmoor Ember Sdn Bhd", "accounts": [{"label": "Ember daily", "bank": "Sample Bank", "number": "000-761"}]},
    {"code": "QGB", "name": "Quillmoor Cinder Sdn Bhd", "accounts": [{"label": "Cinder daily", "bank": "Sample Bank", "number": "000-762"}]},
    {"code": "QGC", "name": "Quillmoor Spark Sdn Bhd", "accounts": [{"label": "Spark daily", "bank": "Sample Bank", "number": "000-763"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def call(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    return r.status_code, (r.get_json(silent=True) or {})


def j(method, path, **kw):
    code, out = call(method, path, **kw)
    assert code == 200, (method, path, code, out)
    return out


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {e["id"]: e["accounts"][0]["id"] for e in meta["entities"]}
QGA, QGB, QGC = IDS["QGA"], IDS["QGB"], IDS["QGC"]
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"
LABEL = db.month_label(M)


def hand(eid, desc, amount):
    return call("post", "/api/payments", json={"entity_id": eid, "month": M, "description": desc, "category": "utility", "amount": amount,
                                              "account_id": ACCT[eid], "due_date": day(20)})


def header(eid, **fields):
    return call("post", "/api/budget/header", json={"entity_id": eid, "month": M, **fields})


def budget_row(eid):
    rows = q("SELECT * FROM budgets WHERE entity_id = ? AND month = ?", (eid, M))
    return rows[0] if rows else None


def lines(eid):
    return q("SELECT * FROM budget_lines WHERE entity_id = ? AND month = ? ORDER BY sort, id", (eid, M))


def said_since(n):
    return [r["what"] for r in q("SELECT what FROM activity ORDER BY id")[n:]]


def said_count():
    return q("SELECT COUNT(*) AS n FROM activity")[0]["n"]


def file_month(eid, closed=True):
    j("post", "/api/months/close", json={"entity_id": eid, "month": M, "closed": closed})


for eid in (QGA, QGB, QGC):
    j("post", "/api/months/open", json={"entity_id": eid, "month": M})

# ---------- a filed month's budget never changes ----------
hand(QGA, "Kiln gas - sample", 300)
j("post", "/api/budget/setup", json={"entity_id": QGA, "month": M})
j("post", "/api/budget/header", json={"entity_id": QGA, "month": M, "balance": 5000, "as_at": day(1)})
typed = j("post", "/api/budget/lines", json={"entity_id": QGA, "month": M, "description": "Bellows mend - sample", "amount": 80})["result"]
file_month(QGA)
before_lines, before_head = lines(QGA), budget_row(QGA)

v = j("get", f"/api/budget?entity={QGA}&month={M}")
check("the budget's reading says when the month was filed", bool(v.get("closed_at")), v.get("closed_at"))
attempts = {
    "adding a line": call("post", "/api/budget/lines", json={"entity_id": QGA, "month": M, "description": "x", "amount": 1}),
    "changing a line": call("patch", f"/api/budget/lines/{typed}", json={"amount": 99}),
    "clearing a line's carried figures": call("patch", f"/api/budget/lines/{typed}", json={"clear_carried": True}),
    "deleting a line": call("delete", f"/api/budget/lines/{typed}"),
    "deleting selected lines": call("post", "/api/budget/lines/delete", json={"ids": [typed]}),
    "a new bank balance": header(QGA, balance=4000),
    "a new balance date": header(QGA, as_at=day(3)),
    "a buffer": header(QGA, buffer_pct=5),
    "a fund requisition": header(QGA, requisition=100),
    "deleting the budget": call("post", "/api/budget/delete", json={"entity_id": QGA, "month": M}),
}
for what, (code, out) in attempts.items():
    check(f"filed month: {what} is refused, saying how to reopen it",
          code == 400 and "is filed" in (out.get("error") or "") and "Reopen" in (out.get("error") or ""), (code, out))
check("...and nothing in the budget changed", lines(QGA) == before_lines and budget_row(QGA) == before_head)

code, out = hand(QGA, "Bellows mend - sample", 80)
if code == 200:
    check("a payment added to a filed month is not linked to its budget line by the app",
          out.get("budget_line") is None and lines(QGA) == before_lines, (out, lines(QGA)))
else:
    check("a payment can't be added to a filed month (so no line is linked either)", lines(QGA) == before_lines)

hand(QGB, "Soot brush - sample", 40)
file_month(QGB)
code, out = call("post", "/api/budget/setup", json={"entity_id": QGB, "month": M})
check("filed month: setting a budget up is refused", code == 400 and "is filed" in (out.get("error") or "") and budget_row(QGB) is None, (code, out))

file_month(QGA, closed=False)
code, out = header(QGA, balance=4000)
check("reopened, the month's budget can be changed again", code == 200 and budget_row(QGA)["balance"] == 4000, (code, out))
v = j("get", f"/api/budget?entity={QGA}&month={M}")
check("...and its reading no longer says it is filed", v.get("closed_at") is None, v.get("closed_at"))

# ---------- History notes the balance, its date, the buffer and the fund requisition ----------
hand(QGC, "Flue clean - sample", 200)
hand(QGC, "Ash bin - sample", 60)
j("post", "/api/budget/setup", json={"entity_id": QGC, "month": M})
n = said_count()
j("post", "/api/budget/header", json={"entity_id": QGC, "month": M, "balance": 10000, "as_at": day(1)})
said = said_since(n)
check("History notes a first balance and its date",
      any("changed the bank balance not entered → RM 10,000.00" in s and f"balance date none → {db.day_label(day(1))}" in s for s in said), said)
n = said_count()
j("post", "/api/budget/header", json={"entity_id": QGC, "month": M, "balance": 9500, "as_at": day(3)})
said = said_since(n)
check("...a new balance and date, with what each was",
      any("bank balance RM 10,000.00 → RM 9,500.00" in s and f"balance date {db.day_label(day(1))} → {db.day_label(day(3))}" in s for s in said), said)
n = said_count()
j("post", "/api/budget/header", json={"entity_id": QGC, "month": M, "buffer_pct": 5, "requisition": 1200})
said = said_since(n)
check("...the buffer and the fund requisition",
      any("buffer none → 5%" in s and "fund requisition the suggestion → RM 1,200.00" in s for s in said), said)
n = said_count()
j("post", "/api/budget/header", json={"entity_id": QGC, "month": M, "balance": 9500, "buffer_pct": 5})
check("...and nothing for figures sent again unchanged", said_since(n) == [], said_since(n))
n = said_count()
j("post", "/api/budget/header", json={"entity_id": QGC, "month": M, "requisition": None})
check("...a fund requisition emptied goes back to the suggestion", any("fund requisition RM 1,200.00 → the suggestion" in s for s in said_since(n)), said_since(n))

# ---------- an empty date is refused ----------
for empty in ("", None):
    code, out = header(QGC, as_at=empty)
    check(f"an empty date ({empty!r}) is refused and the balance keeps its date",
          code == 400 and "date is needed" in (out.get("error") or "") and budget_row(QGC)["as_at"] == day(3), (code, out))

# ---------- Delete budget ----------
pays = q("SELECT * FROM payments WHERE entity_id = ? ORDER BY id", (QGC,))
have = len(lines(QGC))
code, out = call("post", "/api/budget/delete", json={"entity_id": QGC, "month": M, "lines": have + 1})
check("Delete budget from a page that showed another number of lines deletes nothing",
      code == 400 and "changed since" in (out.get("error") or "") and len(lines(QGC)) == have and budget_row(QGC), (code, out))
code, out = call("post", "/api/budget/delete", json={"entity_id": QGC, "month": M, "lines": True})
check("...a line count that isn't a number is refused", code == 400 and budget_row(QGC), (code, out))
n = said_count()
out = j("post", "/api/budget/delete", json={"entity_id": QGC, "month": M, "lines": have})
check("Delete budget removes the lines and the balance, and says how many lines went",
      out["result"] == have and lines(QGC) == [] and budget_row(QGC) is None, (out, lines(QGC)))
check("...never a payment", q("SELECT * FROM payments WHERE entity_id = ? ORDER BY id", (QGC,)) == pays)
said = said_since(n)
check("...History notes it with the lines and the balance it had",
      any(f"Budget for {LABEL} deleted: {have} lines, with the bank balance RM 9,500.00 as at {db.day_label(day(3))}" in s for s in said), said)
v = j("get", f"/api/budget?entity={QGC}&month={M}")
check("...the page then has no stored budget, to set up again", v["stored"] is False, v["stored"])
out = j("post", "/api/budget/setup", json={"entity_id": QGC, "month": M})
check("...and setting it up again makes its lines from the payments", out["result"] == 2 and len(lines(QGC)) == 2, out)
j("post", "/api/budget/delete", json={"entity_id": QGC, "month": M})
code, out = call("post", "/api/budget/delete", json={"entity_id": QGC, "month": M})
check("a month with no stored budget has nothing to delete", code == 400 and "nothing to delete" in (out.get("error") or ""), (code, out))

print()
print("budget_guards_test: " + ("all passed" if not failures else f"{len(failures)} failed"))
raise SystemExit(1 if failures else 0)
