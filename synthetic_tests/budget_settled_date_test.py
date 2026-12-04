"""A budget line whose payment went out after the balance date, at a settled amount below the line (2026-12-04), on
made-up records only, through the real routes. As at a day before the payment went out the line counts what the payment
still had to pay then, never more than the line:
  - a payment made from a bank line of 900, its amount confirmed, on a line of 1,000: 900 before, nothing after;
  - not confirmed (more may still be sent): the whole 1,000 before, as until now;
  - paid more than its line (1,100 confirmed on 1,000): the line's 1,000, as until now;
  - typed by hand at 900 and paid with no bank line: 900 before, nothing after; marked an estimate: the line's 1,000;
  - Still to pay as at that day adds them up so.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_settled_date_test
"""
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-settled-date-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8765}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QSD", "name": "Quillmoor Satin Sdn Bhd", "accounts": [{"label": "Satin daily", "bank": "Sample Bank", "number": "000-801"}]},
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


def j(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:600])
    return r.get_json()


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


def write(why, *statements):
    con = db.connect()
    con.arm("user", "test: " + why)
    ids = [con.execute(sql, args).lastrowid for sql, args in statements]
    con.commit()
    con.disarm()
    con.close()
    return ids


meta = j("get", "/api/meta")
E, A = meta["entities"][0]["id"], meta["entities"][0]["accounts"][0]["id"]
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"
j("post", "/api/months/open", json={"entity_id": E, "month": M})
sid, = write("a bank statement", ("INSERT INTO statements (account_id, month, imported_at) VALUES (?, ?, ?)", (A, M, db.now())))


def from_bank(no, desc, amount):
    bl, = write("a bank line", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status) "
                                "VALUES (?, ?, ?, 'Transfer - sample', ?, 0, 'unmatched')", (sid, no, day(5), -amount)))
    j("post", f"/api/statement-lines/{bl}", json={"create_payment": {"description": desc, "month": M}})
    return q("SELECT payment_id FROM statement_lines WHERE id = ?", (bl,))[0]["payment_id"]


def by_hand(desc, amount, estimate=False):
    pid = j("post", "/api/payments", json={"entity_id": E, "month": M, "description": desc, "category": "utility", "amount": amount,
                                           "account_id": A, "due_date": day(5), "paid_date": day(5)})["id"]
    if estimate:
        write("an estimate", ("UPDATE payments SET amount_is_estimate = 1 WHERE id = ?", (pid,)))
    return pid


confirmed = from_bank(1, "Silk - sample", 900)
open_rest = from_bank(2, "Lace - sample", 900)
over = from_bank(3, "Ribbon - sample", 1100)
typed = by_hand("Buttons - sample", 900)
guessed = by_hand("Zips - sample", 900, estimate=True)
for pid in (confirmed, over):
    j("patch", f"/api/payments/{pid}", json={"amount_confirmed": True})
j("post", "/api/budget/setup", json={"entity_id": E, "month": M})
LINE = {x["payment_id"]: x["id"] for x in j("get", f"/api/budget?entity={E}&month={M}")["lines"]}
for pid in (confirmed, open_rest, over, typed, guessed):
    j("patch", f"/api/budget/lines/{LINE[pid]}", json={"amount": 1000})


def left(as_at):
    v = j("get", f"/api/budget?entity={E}&month={M}&as_at={as_at}")
    return {x["payment_id"]: x["to_pay"] for x in v["lines"]}, v["totals"].get("MYR")


before, total_before = left(day(1))
after, total_after = left(day(10))
check("a line of 1,000 whose payment went out later at a confirmed 900 counts 900 as at a day before, nothing after",
      before[confirmed] == 900 and after[confirmed] == 0, (before[confirmed], after[confirmed]))
check("...not confirmed (more may still be sent), it counts the whole 1,000 before", before[open_rest] == 1000, before[open_rest])
check("...paid more than its line, it counts the line's 1,000, never more", before[over] == 1000, before[over])
check("a payment typed at 900 and paid with no bank line counts 900 before, nothing after",
      before[typed] == 900 and after[typed] == 0, (before[typed], after[typed]))
check("...marked an estimate, the line's 1,000", before[guessed] == 1000, before[guessed])
check("Still to pay as at the day before adds them up so", total_before == 900 + 1000 + 1000 + 900 + 1000, total_before)

print()
print("budget_settled_date_test: " + ("all passed" if not failures else f"{len(failures)} failed"))
raise SystemExit(1 if failures else 0)
