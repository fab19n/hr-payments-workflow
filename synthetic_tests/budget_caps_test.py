"""A budget line amount and the bank balance are capped as the other budget figures are, and the balance date is taken only
near the budget's month (review R19), on made-up records only, through the real routes:
  - a line amount over the cap (a slip of extra zeros) is refused, on a new line and on a line changed, and nothing is
    saved; one at the cap is taken;
  - a bank balance over the cap, or below minus the cap, is refused; an overdraft (below 0) is still taken;
  - a balance date before the start of the month before, or after the end of the month after, is refused with the dates
    allowed, and the date kept stays; the first and last days allowed are taken;
  - each refusal is in plain words.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_caps_test
"""
import calendar
import json
import os
import sqlite3
import tempfile
from datetime import date, timedelta
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-caps-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8768}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QFD", "name": "Quillfern Dawn Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Dawn daily", "bank": "Sample Bank", "number": "000-771"}]},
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
E = meta["entities"][0]
EID, ACCT = E["id"], E["accounts"][0]["id"]
check("the company is kept here, not in SQL Account", not E.get("uses_sql"), E)
M = db.current_cycle()
N = db.shift_month(M, 1)


def add(month, desc, amount):
    return j("post", "/api/payments", json={"entity_id": EID, "month": month, "description": desc, "category": "utility",
                                            "amount": amount, "account_id": ACCT, "due_date": f"{month}-20"})["id"]


def line_of(month, desc):
    return q("SELECT * FROM budget_lines WHERE entity_id = ? AND month = ? AND description = ?", (EID, month, desc))[0]


for m in (M, N):
    j("post", "/api/months/open", json={"entity_id": EID, "month": m})
add(M, "Made-up water bill", 300)
j("post", "/api/budget/setup", json={"entity_id": EID, "month": M})
lid = line_of(M, "Made-up water bill")["id"]


def lines_now():
    return q("SELECT id, amount FROM budget_lines WHERE entity_id = ? AND month = ? ORDER BY id", (EID, M))


def hdr():
    return q("SELECT balance, as_at FROM budgets WHERE entity_id = ? AND month = ?", (EID, M))[0]


# ---------- line amounts ----------
was = lines_now()
code, out = call("post", "/api/budget/lines", json={"entity_id": EID, "month": M, "description": "Made-up slip", "amount": 1e15})
check("a new line of RM 1,000,000,000,000,000 is refused", code == 400, (code, out))
check("...in plain words naming the most taken", "too large" in out.get("error", "") and "1,000,000,000,000" in out.get("error", ""), out)
check("...and no line is added", lines_now() == was, lines_now())
code, out = call("patch", f"/api/budget/lines/{lid}", json={"amount": "5000000000000"})
check("changing a line's amount to over the cap is refused", code == 400 and "too large" in out.get("error", ""), (code, out))
check("...and the line keeps its amount", line_of(M, "Made-up water bill")["amount"] == 300, line_of(M, "Made-up water bill"))
code, out = call("patch", f"/api/budget/lines/{lid}", json={"amount": 1e12})
check("an amount at the cap is taken", code == 200 and line_of(M, "Made-up water bill")["amount"] == 1e12, (code, out))
j("patch", f"/api/budget/lines/{lid}", json={"amount": 300})

# ---------- the bank balance ----------
j("post", "/api/budget/header", json={"entity_id": EID, "month": M, "balance": 5000, "as_at": f"{M}-05"})
for bad in (1e15, -1e15, "2000000000000"):
    code, out = call("post", "/api/budget/header", json={"entity_id": EID, "month": M, "balance": bad})
    check(f"a bank balance of {bad} is refused in plain words", code == 400 and "too large" in out.get("error", ""), (code, out))
check("...and the balance kept stays", hdr()["balance"] == 5000, hdr())
code, out = call("post", "/api/budget/header", json={"entity_id": EID, "month": M, "balance": -2500})
check("an overdraft (a balance below 0) is still taken", code == 200 and hdr()["balance"] == -2500, (code, out, hdr()))

# ---------- the balance date ----------
P = db.shift_month(M, -1)
first = f"{P}-01"
y, m = int(N[:4]), int(N[5:7])
last = f"{N}-{calendar.monthrange(y, m)[1]:02d}"
before_first = (date.fromisoformat(first) - timedelta(days=1)).isoformat()
after_last = (date.fromisoformat(last) + timedelta(days=1)).isoformat()
for bad in (before_first, after_last, "2099-12-31", "2020-01-01"):
    code, out = call("post", "/api/budget/header", json={"entity_id": EID, "month": M, "as_at": bad})
    check(f"a balance date of {bad} is refused", code == 400, (code, out))
    check("...saying the dates allowed", db.day_label(first) in out.get("error", "") and db.day_label(last) in out.get("error", ""), out)
check("...and the date kept stays", hdr()["as_at"] == f"{M}-05", hdr())
for good in (first, last):
    code, out = call("post", "/api/budget/header", json={"entity_id": EID, "month": M, "as_at": good})
    check(f"a balance date of {good} (the edge of what is allowed) is taken", code == 200 and hdr()["as_at"] == good, (code, out, hdr()))

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "budget_caps_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
