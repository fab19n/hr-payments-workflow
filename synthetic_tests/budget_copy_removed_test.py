"""A budget line marked "Payment removed: not counted" is not copied into the next month's budget (review R18), on
made-up records only, through the real routes:
  - Set up budget in the month after leaves such a line out, so its warning and its amount don't come back each month;
  - the other lines are copied as before, in their order, and History says how many were left out;
  - the month before's line is left as it was.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_copy_removed_test
"""
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-copy-removed-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8767}), encoding="utf-8")  # never the live app's port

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


gone = add(M, "Made-up water bill", 300)
add(M, "Made-up hall hire", 450)
add(M, "Made-up cleaning", 80)
j("post", "/api/budget/setup", json={"entity_id": EID, "month": M})
j("delete", f"/api/payments/{gone}")
was = line_of(M, "Made-up water bill")
check("the removed payment's line is marked in its own month", was["payment_removed"] is not None and was["payment_id"] is None, was)
add(N, "Made-up hall hire", 450)
add(N, "Made-up cleaning", 80)
said = q("SELECT COUNT(*) AS n FROM activity")[0]["n"]
out = j("post", "/api/budget/setup", json={"entity_id": EID, "month": N})
got = q("SELECT * FROM budget_lines WHERE entity_id = ? AND month = ? ORDER BY sort, id", (EID, N))
check("the next month's budget leaves the line out", [x["description"] for x in got] == ["Made-up hall hire", "Made-up cleaning"],
      [(x["description"], x["amount"], x["payment_removed"]) for x in got])
check("...no line of it is marked as having lost its payment", all(x["payment_removed"] is None for x in got), got)
check("...the others are linked to the month's payments", all(x["payment_id"] for x in got), got)
v = j("get", f"/api/budget?entity={EID}&month={N}")
check("...and its page says nothing of a removed payment", not any(x["status"]["code"] == "payment_removed" for x in v["lines"]), v["lines"])
check("...nor counts the 300 in the line totals", v["sums"]["MYR"]["budget"] == 530, v["sums"])
words = [r["what"] for r in q("SELECT what FROM activity ORDER BY id")[said:]]
check("History says a line whose payment was removed was not copied",
      any("1 line of " in w and "whose payment was removed was not copied" in w for w in words), words)
check("the month before's line is left as it was", line_of(M, "Made-up water bill") == was)

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "budget_copy_removed_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
