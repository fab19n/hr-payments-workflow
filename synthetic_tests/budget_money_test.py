"""The Budget money fixes of 2026-12-03, on made-up records only, through the real routes. Before them, Still to pay and
Funds to request counted money that had already gone out. It checks:
  - a line whose payment was paid by bank lines below the line's amount, the amount then confirmed at what was paid, has
    nothing left to pay (the payment itself has nothing left), as at a date on or after the bank line; before that date, or
    while the payment still has some of its amount to pay (sent in parts), the line keeps the rest as before;
  - a payment deleted leaves its line on the budget, marked payment_removed, counting nothing (not in Still to pay, not in
    Budgeted, not in the approval sheet's rows, not warned of as counted twice), its status saying so; linked again by hand,
    or by the app when the payment is added again, it counts again and the mark goes;
  - a payment added by hand, from a bank line or from SQL is linked by the app to the one stored line of its month it matches
    (same currency, on no payment: same recurring payment and description, same recurring payment, or same description), and
    the hand-added one's answer names the line; two lines matching, another currency, a month with no stored budget: none is
    linked; deleting a payment the app linked (its Undo) puts the line back unlinked and counted, never marked removed;
  - the records are updated to 43 and the two new columns are there.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_money_test
"""
import json
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-money-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8765}), encoding="utf-8")  # never the live app's port

from hrp import budget, config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QLA", "name": "Quillmoor Lantern Sdn Bhd", "accounts": [
        {"label": "Lantern daily", "bank": "Sample Bank", "number": "000-731"},
        {"label": "Lantern dollars", "bank": "Sample Bank", "number": "000-732", "currency": "USD"}]},
    {"code": "QLB", "name": "Quillmoor Wick Sdn Bhd", "accounts": [{"label": "Wick daily", "bank": "Sample Bank", "number": "000-733"}]},
    {"code": "QLC", "name": "Quillmoor Flint Sdn Bhd", "accounts": [{"label": "Flint daily", "bank": "Sample Bank", "number": "000-734"}]},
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
    """Changes made straight to the records, in the audit trail as a person's."""
    con = db.connect()
    con.arm("user", "test: " + why)
    out = []
    for sql, args in statements:
        out.append(con.execute(sql, args).lastrowid)
    con.commit()
    con.disarm()
    con.close()
    return out


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {e["code"]: [a["id"] for a in e["accounts"]] for e in meta["entities"]}
QLA, QLB, QLC = IDS["QLA"], IDS["QLB"], IDS["QLC"]
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"


def hand(eid, desc, amount, due=20, paid=None, acct=None):
    """A payment out added by hand; the whole answer."""
    return j("post", "/api/payments", json={"entity_id": eid, "month": M, "description": desc, "category": "utility", "amount": amount,
                                            "account_id": acct or ACCT[{QLA: "QLA", QLB: "QLB", QLC: "QLC"}[eid]][0],
                                            "due_date": day(due), "paid_date": day(paid) if paid else None})


def view(eid, as_at=None):
    return j("get", f"/api/budget?entity={eid}&month={M}" + (f"&as_at={as_at}" if as_at else ""))


def line_of(v, lid):
    return next(x for x in v["lines"] if x["id"] == lid)


def stored(lid):
    return q("SELECT * FROM budget_lines WHERE id = ?", (lid,))[0]


def typed(eid, desc, amount, currency="MYR"):
    return j("post", "/api/budget/lines", json={"entity_id": eid, "month": M, "description": desc, "amount": amount, "currency": currency})["result"]


def bank_line(eid, amount, d, pid=None):
    """A bank statement line of the company's ringgit account, linked to payment pid when given. Returns its id."""
    sid, = write("a bank statement", ("INSERT INTO statements (account_id, month, imported_at) VALUES (?, ?, ?)",
                                      (ACCT[{QLA: "QLA", QLB: "QLB", QLC: "QLC"}[eid]][0], M, db.now())))
    lid, = write("a bank line", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status) "
                                 "VALUES (?, 1, ?, 'Transfer - sample', ?, 0, ?, ?)", (sid, day(d), -amount, pid, "matched" if pid else "unmatched")))
    return lid


ver = q("PRAGMA user_version")[0]["user_version"]
cols = {r["name"] for r in q("PRAGMA table_info(budget_lines)")}
check("the records are updated to 43 and budget lines have payment_removed and linked_auto",
      ver >= 43 and {"payment_removed", "linked_auto"} <= cols, (ver, cols))

for eid in (QLA, QLB):
    j("post", "/api/months/open", json={"entity_id": eid, "month": M})

# ---------- 1. a payment's amount confirmed below its line, paid by bank ----------
P_LAMP = hand(QLA, "Lamp oil - sample", 1000)["id"]
P_PART = hand(QLA, "Lantern glass - sample", 1000)["id"]
j("post", "/api/budget/setup", json={"entity_id": QLA, "month": M})
L_LAMP = next(x["id"] for x in view(QLA)["lines"] if x["payment_id"] == P_LAMP)
L_PART = next(x["id"] for x in view(QLA)["lines"] if x["payment_id"] == P_PART)
bank_line(QLA, 900, 5, P_LAMP)
j("patch", f"/api/payments/{P_LAMP}", json={"amount": 900, "paid_date": day(5)})
bank_line(QLA, 600, 5, P_PART)  # part of 1,000: the rest is still to be sent
v = view(QLA, day(10))
x = line_of(v, L_LAMP)
check("a line paid by bank below its amount, the payment's amount confirmed at what was paid, has nothing left to pay",
      x["to_pay"] == 0 and x["status"]["text"] == "Settled RM 100.00 under", x)  # the wording of the budget leftovers fix
check("...while a line still waiting for the rest of its payment says what it is under by",
      line_of(v, L_PART)["status"]["text"] == "Under by RM 400.00", line_of(v, L_PART)["status"])
check("...and Still to pay no longer counts the 100 already settled", v["totals"].get("MYR") == 400, v["totals"])
check("a payment sent in parts (its amount not yet paid in full) keeps the rest of its line", line_of(v, L_PART)["to_pay"] == 400,
      line_of(v, L_PART))
# 2026-12-04: once paid in full at a settled amount, as at a day before it went out the line counts what was still to pay
# then (the settled 900), not its own 1,000 (budget_settled_date_test).
check("as at a day before the bank line, the line counts the payment's settled 900, all still to pay then",
      line_of(view(QLA, day(3)), L_LAMP)["to_pay"] == 900,
      line_of(view(QLA, day(3)), L_LAMP))

# ---------- 2. a payment deleted leaves its line, not counted ----------
P_WICK = hand(QLB, "Wick cotton - sample", 400)["id"]
P_KEEP = hand(QLB, "Wick wax - sample", 150)["id"]
j("post", "/api/budget/setup", json={"entity_id": QLB, "month": M})
L_WICK = next(x["id"] for x in view(QLB)["lines"] if x["payment_id"] == P_WICK)
before = view(QLB, day(10))
j("delete", f"/api/payments/{P_WICK}")
v = view(QLB, day(10))
x = line_of(v, L_WICK)
check("a deleted payment's line stays on the budget, on no payment, marked as its payment removed",
      x["payment_id"] is None and x.get("payment_removed") and stored(L_WICK).get("payment_removed"), (x, stored(L_WICK)))
check("...counts nothing in Still to pay", x["to_pay"] == 0 and v["totals"].get("MYR") == 150, (x["to_pay"], v["totals"]))
check("...and says so in its status", x["status"]["code"] == "payment_removed" and "not counted" in x["status"]["text"], x["status"])
check("...nor in Budgeted (the sums of the lines)", v["sums"]["MYR"]["budget"] == before["sums"]["MYR"]["budget"] - 400,
      (before["sums"], v["sums"]))
check("...nor is it warned of as counted twice", not v["double_counts"] and not v["typed_and_unlined"], (v["double_counts"], v["typed_and_unlined"]))
con = db.connect()
try:
    sh = budget.sheet(con, QLB, M, day(10))
finally:
    con.close()
check("...nor is it on the approval sheet (the Excel)",
      all(r.get("line_id") != L_WICK for s in sh["sections"].values() for r in s) and sh["totals"].get("MYR") == 150, sh["totals"])
again = hand(QLB, "Wick cotton - sample", 400)
x = line_of(view(QLB, day(10)), L_WICK)
check("the payment added again by hand is linked to the line by the app, which counts again with the mark gone",
      again.get("budget_line") == "Wick cotton - sample" and x["payment_id"] == again["id"] and x["to_pay"] == 400
      and not stored(L_WICK).get("payment_removed"), (again, x))
P_WICK2 = again["id"]
j("patch", f"/api/budget/lines/{L_WICK}", json={"payment_id": None})
j("delete", f"/api/payments/{P_WICK2}")  # on no line now: nothing to mark
L_GONE = next(x["id"] for x in view(QLB)["lines"] if x["payment_id"] == P_KEEP)
j("delete", f"/api/payments/{P_KEEP}")
P_NEW = hand(QLB, "Another thing - sample", 150)["id"]
j("patch", f"/api/budget/lines/{L_GONE}", json={"payment_id": P_NEW})
x = line_of(view(QLB, day(10)), L_GONE)
check("a removed line linked again by hand counts again, its mark gone",
      x["payment_id"] == P_NEW and x["to_pay"] == 150 and not stored(L_GONE).get("payment_removed") and not x.get("payment_removed"), x)

# ---------- 3. the app links a payment just added to the one line it matches ----------
L_OIL = typed(QLA, "Lantern Oil Refill - sample", 200)
added = hand(QLA, "  lantern oil refill - SAMPLE ", 200, paid=3)
v = view(QLA, day(10))
x = line_of(v, L_OIL)
check("a payment added by hand matching one typed line (description, capitals and spaces aside) is linked to it by the app",
      x["payment_id"] == added["id"] and stored(L_OIL).get("linked_auto") == added["id"], (x, stored(L_OIL)))
check("...the answer names the line", added.get("budget_line") == "Lantern Oil Refill - sample", added)
check("...and the money paid is no longer counted as still to pay (once, through the line)",
      x["to_pay"] == 0 and not any(u["payment_id"] == added["id"] for u in v["unlined"]), (x, v["unlined"]))
total_before_undo = view(QLA, day(10))["totals"].get("MYR")
j("delete", f"/api/payments/{added['id']}")  # the toast's Undo
x = line_of(view(QLA, day(10)), L_OIL)
check("deleting a payment the app linked (its Undo) puts the line back unlinked and counted, never marked removed",
      x["payment_id"] is None and not x.get("payment_removed") and x["to_pay"] == 200 and stored(L_OIL).get("linked_auto") is None
      and view(QLA, day(10))["totals"].get("MYR") == total_before_undo + 200, x)

L_TWIN1, L_TWIN2 = typed(QLA, "Mantle - sample", 80), typed(QLA, "Mantle - sample", 90)
twin = hand(QLA, "Mantle - sample", 80)
check("two lines matching: neither is linked, and the answer names none",
      "budget_line" not in twin and stored(L_TWIN1)["payment_id"] is None and stored(L_TWIN2)["payment_id"] is None, twin)
L_USD = typed(QLA, "Freight - sample", 50, "USD")
myr = hand(QLA, "Freight - sample", 50)
check("a line in another currency is not linked", "budget_line" not in myr and stored(L_USD)["payment_id"] is None, myr)
L_TAKEN = typed(QLA, "Chimney - sample", 30)
first = hand(QLA, "Chimney - sample", 30)
second = hand(QLA, "Chimney - sample", 30)
check("a line already on a payment is not taken by the next",
      stored(L_TAKEN)["payment_id"] == first["id"] and "budget_line" not in second, (first, second))
nobud = hand(QLC, "Flint - sample", 10)
check("a month with no stored budget links nothing", "budget_line" not in nobud, nobud)

L_BANK = typed(QLA, "Burner repair - sample", 120)
bl = bank_line(QLA, 120, 8)
j("post", f"/api/statement-lines/{bl}", json={"create_payment": {"description": "Burner repair - sample", "category": "utility"}})
pid = q("SELECT payment_id FROM statement_lines WHERE id = ?", (bl,))[0]["payment_id"]
check("a payment created from a bank line is linked to the one line it matches", pid and stored(L_BANK)["payment_id"] == pid,
      (pid, stored(L_BANK)))

L_SQL = typed(QLA, "Wick trimmer - sample", 45)
imp, = write("an SQL import", ("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'sample.xlsx', ?, 1, 0)",
                               (QLA, db.now())))
sid, = write("an SQL voucher", ("INSERT INTO sql_entries (import_id, entity_id, doc_no, doc_date, description, payee, amount, direction, kind) "
                                "VALUES (?, ?, 'PV-SAMPLE-1', ?, 'Wick trimmer - sample', 'Sample Trader', 45, 'out', 'voucher')",
                                (imp, QLA, day(9))))
j("post", f"/api/sql/entries/{sid}", json={"create_payment": {}})
spid = q("SELECT payment_id FROM sql_entries WHERE id = ?", (sid,))[0]["payment_id"]
check("a payment created from an SQL voucher is linked to the one line it matches", spid and stored(L_SQL)["payment_id"] == spid,
      (spid, stored(L_SQL)))
check("each link the app made is in the activity log",
      len(q("SELECT * FROM activity WHERE what LIKE '%to the payment just added%'")) >= 4,
      q("SELECT what FROM activity ORDER BY id DESC LIMIT 8"))

# ---------- review round 1 ----------
# A payment whose amount is only what the bank lines so far add up to (left blank, filled in from them) is not settled.
L_CONTRACT = typed(QLA, "Glazier - sample", 1000)
blank = hand(QLA, "Glazier - sample", None)
bank_line(QLA, 600, 4, blank["id"])
with db.connect() as con:
    con.arm("user", "test: the bank line's total taken as the amount, as linking it does")
    from hrp import statements
    statements.take_line_total(con, blank["id"])
    con.commit()
    con.disarm()
x = line_of(view(QLA, day(10)), L_CONTRACT)
check("a payment left blank, its amount filled in from the first bank line of several, keeps the rest of its line",
      blank.get("budget_line") == "Glazier - sample" and q("SELECT amount FROM payments WHERE id = ?", (blank["id"],))[0]["amount"] == 600
      and x["to_pay"] == 400, (blank, x))
j("patch", f"/api/payments/{blank['id']}", json={"amount": 600, "amount_confirmed": True})  # the payment's confirm
check("...once a person confirms the amount at what was paid, the line has nothing left",
      line_of(view(QLA, day(10)), L_CONTRACT)["to_pay"] == 0, line_of(view(QLA, day(10)), L_CONTRACT))
L_KILN = typed(QLA, "Kiln part - sample", 500)
bl2 = bank_line(QLA, 200, 6)
j("post", f"/api/statement-lines/{bl2}", json={"create_payment": {"description": "Kiln part - sample", "category": "utility"}})
x = line_of(view(QLA, day(10)), L_KILN)
check("a payment made from a bank line (its amount that line's) and linked by the app to a bigger line keeps the rest of it",
      x["payment_id"] and x["to_pay"] == 300, x)

# The Undo of a link the app made puts the line's type and recurring payment back, but never takes a pay type away.
R_LEASE = j("post", "/api/payees", json={"entity_id": QLA, "name": "Hearth lease - sample", "desc_template": "Hearth lease - sample",
                                         "category": "rental", "amount": 900, "due_day": 25, "month_offset": 0,
                                         "account_id": ACCT["QLA"][0]})["id"]
L_RENT = typed(QLA, "Hearth rent - sample", 900)
write("the typed line is the lease's, typed rental", ("UPDATE budget_lines SET category = 'rental', payee_id = ? WHERE id = ?", (R_LEASE, L_RENT)))
rent = hand(QLA, "Hearth rent - sample", 900)
linked_as = (stored(L_RENT)["category"], stored(L_RENT)["payee_id"], stored(L_RENT)["payment_id"])
j("delete", f"/api/payments/{rent['id']}")
check("undoing a payment the app linked puts back the line's own type and recurring payment",
      linked_as[2] == rent["id"] and (stored(L_RENT)["category"], stored(L_RENT)["payee_id"], stored(L_RENT)["payment_id"]) == ("rental", R_LEASE, None)
      and not stored(L_RENT).get("linked_auto_was"), (linked_as, stored(L_RENT)))
L_FEE = typed(QLA, "Director fee - sample", 700)
fee = j("post", "/api/payments", json={"entity_id": QLA, "month": M, "description": "Director fee - sample", "category": "director", "amount": 700,
                                       "account_id": ACCT["QLA"][0], "due_date": day(20)})
j("delete", f"/api/payments/{fee['id']}")
check("...but a line given a pay type by the link keeps it after the Undo (its amount never shows as a bill's)",
      fee.get("budget_line") == "Director fee - sample" and stored(L_FEE)["category"] == "director" and stored(L_FEE)["payment_id"] is None,
      (fee, stored(L_FEE)))

# A removed line copied into the next month, with no payment there to link to, still counts nothing.
P_DYE = hand(QLB, "Wick dye - sample", 60)["id"]
L_DYE = j("post", "/api/budget/lines", json={"entity_id": QLB, "month": M, "payment_id": P_DYE})["result"]
j("delete", f"/api/payments/{P_DYE}")
NEXT = db.shift_month(M, 1)
j("post", "/api/budget/setup", json={"entity_id": QLB, "month": NEXT})
v = j("get", f"/api/budget?entity={QLB}&month={NEXT}&as_at={NEXT}-10")
copy = next((x for x in v["lines"] if x["description"] == "Wick dye - sample"), None)
check("a line whose payment was removed, copied into the next month with no payment to link to, still counts nothing",
      copy is not None and copy["payment_removed"] and copy["to_pay"] == 0, copy)

shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\nbudget_money_test: all passed")
