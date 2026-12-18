"""A filed month's payments waiting for their bank line stay waiting until it is reopened (owner's decision, batch 7 A4),
on made-up records only.

A payment booked to an account whose bank account had no GL code keeps its booked line alone, waiting for the bank's.
Giving the bank account its code in Setup made the bank's line of every such payment but a filed month's, without saying
so; a bank account set on a filed month's payment by itself (by the records, not through a person's save, which is
refused there; Setup no longer sets one either: filed_pin_account_test) made it there too, and reopening the month left it to a person to save again. Now, for a company kept in SQL Account:
1. Setup's save of the code makes the open month's bank line, leaves the filed month's waiting, and says "1 payment in
   filed months left: they get their bank line when the month is reopened."
2. A bank account set on a filed month's waiting payment by itself (the trigger acctline_wait_bank) makes no bank line,
   and a two-line entry's bank line isn't moved there either (acctline_bank); in an open month both still happen.
3. The payment dialog says the line is made when the month is reopened.
4. Reopening the month (the Monthly checklist's Reopen) makes the bank's line, said in the activity log.
5. Records made before keep the old triggers until start-up: acctlines.ensure puts this version's words in their place.

Run: .venv\\Scripts\\python -m synthetic_tests.filed_bank_line_wait_test
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-filed-bank-line-wait-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import acctlines, config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXW", "name": "Example Waiting Lines Sdn Bhd", "accounts": [
        {"label": "Main", "bank": "Example Bank", "number": "000-881"}, {"label": "Petty", "bank": "Example Bank", "number": "000-882"},
        {"label": "Spare", "bank": "Example Bank", "number": "000-883"}]},
]}), encoding="utf-8")


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    print(f"PASS {name}")


def run(sql, args=()):
    con = db.connect()
    con.arm("user", "test: made-up records")
    con.execute(sql, args)
    con.commit()
    con.close()


def q(sql, args=()):
    with sqlite3.connect(config.DB_PATH) as r:
        r.row_factory = sqlite3.Row
        return [dict(x) for x in r.execute(sql, args)]


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
EID = q("SELECT id FROM entities WHERE code = 'EXW'")[0]["id"]
MAIN, PETTY, SPARE = [q("SELECT id FROM accounts WHERE label = ?", (n,))[0]["id"] for n in ("Main", "Petty", "Spare")]
run("UPDATE accounts SET gl_code = '3100-001' WHERE id = ?", (MAIN,))
run("UPDATE accounts SET gl_code = '3100-003' WHERE id = ?", (SPARE,))


def j(method, path, **kw):
    r = getattr(c, method)(BASE + path, headers=H, **kw)
    out = r.get_json(silent=True) or {}
    assert r.status_code == 200, (method, path, r.status_code, out)
    return out


def waiting(month, desc, account, amount=120):
    """A payment of the month whose Booked to entry waits for the bank's line: its booked line alone."""
    con = db.connect()
    con.arm("user", "test: a payment waiting for its bank line")
    pid = con.execute("""INSERT INTO payments (entity_id, month, account_id, category, description, amount, due_date, direction, created_at)
                         VALUES (?, ?, ?, 'utility', ?, ?, ?, 'out', ?)""", (EID, month, account, desc, amount, month + "-10", db.now())).lastrowid
    con.execute("""INSERT INTO payment_lines (payment_id, entity_id, line_no, account_code, debit, credit, role, fill_source)
                   VALUES (?, ?, 1, '6100-01', ?, 0, 'booked', 'same')""", (pid, EID, amount))
    con.commit()
    con.close()
    return pid


def two_lines(month, desc, account, code, amount=80):
    con = db.connect()
    con.arm("user", "test: a two-line entry")
    pid = con.execute("""INSERT INTO payments (entity_id, month, account_id, category, description, amount, due_date, direction, created_at)
                         VALUES (?, ?, ?, 'utility', ?, ?, ?, 'out', ?)""", (EID, month, account, desc, amount, month + "-12", db.now())).lastrowid
    con.execute("""INSERT INTO payment_lines (payment_id, entity_id, line_no, account_code, debit, credit, role, fill_source)
                   VALUES (?, ?, 1, '6300-01', ?, 0, 'booked', 'same'), (?, ?, 2, ?, 0, ?, 'bank', 'same')""",
                (pid, EID, amount, pid, EID, code, amount))
    con.commit()
    con.close()
    return pid


def lines(pid):
    return [(r["account_code"], r["role"]) for r in q("SELECT * FROM payment_lines WHERE payment_id = ? ORDER BY line_no", (pid,))]


def view(pid):
    p = q("SELECT month FROM payments WHERE id = ?", (pid,))[0]
    m = j("get", f"/api/month?entity={EID}&month={p['month']}")
    return next(x for x in m["payments"] if x["id"] == pid)["entry"]


for m in ("2026-10", "2026-11"):
    j("post", "/api/months/open", json={"entity_id": EID, "month": m})
P_FILED = waiting("2026-10", "Example Lorem power October", PETTY)
P_OPEN = waiting("2026-11", "Example Lorem power November", PETTY)
P_NONE = waiting("2026-10", "Example Ipsum water October", None)
P_NONE_OPEN = waiting("2026-11", "Example Ipsum water November", None)
P_TWO = two_lines("2026-10", "Example Dolor gas October", MAIN, "3100-001")
P_TWO_OPEN = two_lines("2026-11", "Example Dolor gas November", MAIN, "3100-001")
j("post", "/api/months/close", json={"entity_id": EID, "month": "2026-10", "closed": True})

# ---------- 1. Setup's save of the code ----------
r = j("patch", f"/api/setup/accounts/{PETTY}", json={"fields": {"gl_code": "3100-002"}})
check("the open month's waiting payment gets its bank line on the new code", lines(P_OPEN) == [("6100-01", "booked"), ("3100-002", "bank")], lines(P_OPEN))
check("the filed month's is left waiting", lines(P_FILED) == [("6100-01", "booked")], lines(P_FILED))
check("Setup's save says so", "1 payment in filed months left: they get their bank line when the month is reopened." in r.get("notes", []),
      r.get("notes"))
r = j("patch", f"/api/setup/accounts/{PETTY}", json={"fields": {"notes": "made-up note"}})
check("a save that doesn't change the code says nothing of it", not any("filed months left" in n for n in r.get("notes", [])), r.get("notes"))

# ---------- 2. a bank account set by itself ----------
run("UPDATE payments SET account_id = ? WHERE id IN (?, ?)", (SPARE, P_NONE, P_NONE_OPEN))
check("a bank account set on a filed month's waiting payment makes no bank line there", lines(P_NONE) == [("6100-01", "booked")], lines(P_NONE))
check("...in an open month it does, as before", lines(P_NONE_OPEN) == [("6100-01", "booked"), ("3100-003", "bank")], lines(P_NONE_OPEN))
run("UPDATE payments SET account_id = ? WHERE id IN (?, ?)", (SPARE, P_TWO, P_TWO_OPEN))
check("a filed month's two-line entry keeps its bank line where it was", lines(P_TWO) == [("6300-01", "booked"), ("3100-001", "bank")], lines(P_TWO))
check("...an open month's follows the bank account, as before", lines(P_TWO_OPEN) == [("6300-01", "booked"), ("3100-003", "bank")], lines(P_TWO_OPEN))

# ---------- 3. the dialog ----------
v = view(P_FILED)
check("the dialog says the bank's line is made when the month is reopened",
      [n["kind"] for n in v["notes"]] == ["bank_missing"] and v["notes"][0]["text"].endswith("It is made when the month is reopened."), v["notes"])

# ---------- 4. reopening ----------
j("post", "/api/months/close", json={"entity_id": EID, "month": "2026-10", "closed": False})
check("reopening makes the filed month's bank lines", lines(P_FILED) == [("6100-01", "booked"), ("3100-002", "bank")]
      and lines(P_NONE) == [("6100-01", "booked"), ("3100-003", "bank")], (lines(P_FILED), lines(P_NONE)))
amt = q("SELECT debit, credit FROM payment_lines WHERE payment_id = ? AND role = 'bank'", (P_FILED,))[0]
check("...for the payment's amount, on the credit side of money out", amt == {"debit": 0, "credit": 120}, amt)
check("...and the dialog no longer says it is missing", not view(P_FILED)["notes"], view(P_FILED)["notes"])
check("the activity log says it", any("Made the bank's account line of 2 payments of EXW October 2026" in r["what"]
                                      for r in q("SELECT what FROM activity")))

# ---------- 5. records made before ----------
con = db.connect()
old = acctlines.TRIGGERS["acctline_wait_bank"].replace(f" AND {acctlines._OPEN}", "")
con.execute("DROP TRIGGER acctline_wait_bank")
con.execute(old)
con.commit()
put = acctlines.ensure(con)
con.commit()
now_sql = con.execute("SELECT sql FROM sqlite_master WHERE name = 'acctline_wait_bank'").fetchone()[0]
check("start-up puts this version's trigger in place of an older one", put == ["acctline_wait_bank"] and "closed_at" in now_sql, (put, now_sql))
check("...and changes nothing when they are this version's", acctlines.ensure(con) == [])
con.close()
print("All filed bank line checks passed.")
