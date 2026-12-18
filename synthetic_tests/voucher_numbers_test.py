"""Our own voucher numbers (update 50, hrp/vouchers.py), on made-up records only.

- The update numbers the payments there are once: those of a company Kept in SQL Account whose voucher date (paid date,
  else due date) is in the current calendar month or later, in order of that date, then of when each was added.
- Every route that creates a payment gives it exactly one number: Add payment, month set-up, a recurring payment saved
  and its Add to month, a bank line (and the review screen), an SQL entry and Create payments.
- PV for money out, OR for money in, counted per company, kind and month of the voucher date, three digits and past 999.
- A number never changes and is never given again: not after Remove, an Undo of the add or a payment removed with its bank
  line or SQL entry, nor when SQLite gives a removed payment's id to a new one. A refused or previewed change uses none.
- A records.db restored from a backup counts on from the note in the records folder, so no number is given twice.
- Shown as Our no. beside SQL no. in the payment dialog, the register, the month's Excel report (with a sheet of every number
  of the month, the cancelled ones and why) and search. A company Kept here gets none.

Run: .venv\\Scripts\\python -m synthetic_tests.voucher_numbers_test
"""
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-voucher-numbers-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from openpyxl import load_workbook  # noqa: E402

from hrp import audit, config, db, vouchers  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402
from synthetic_tests.flags import KEEP_GOING  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXV", "name": "Example Voucher Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-401"}]},
    {"code": "EXH", "name": "Example Here Trading", "uses_sql": False, "accounts": [{"label": "Current", "bank": "Example Bank", "number": "000-402"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900].encode("ascii", "backslashreplace").decode())
        if not KEEP_GOING:
            sys.exit(1)


def run(sql, args=()):
    con = db.connect()
    con.arm("user", "test: made-up records")
    out = con.execute(sql, args)
    last = out.lastrowid
    con.commit()
    con.close()
    return last


def q(sql, args=()):
    con = db.connect()
    got = [dict(r) for r in con.execute(sql, args)]
    con.close()
    return got


db.init()
ids = {r["code"]: r["id"] for r in q("SELECT id, code FROM entities")}
EXV, EXH = ids["EXV"], ids["EXH"]
acct = {r["entity_id"]: r["id"] for r in q("SELECT id, entity_id FROM accounts")}

# =============================== the update numbers the payments there are, once ===============================
# The records as they were at update 49: no voucher tables, triggers or voucher date.
con = db.connect()
con.arm("migration", "test: the records as they were before update 50")
audit.drop_triggers(con)
for name in vouchers.TRIGGERS:
    con.execute(f"DROP TRIGGER IF EXISTS {name}")
con.execute("DROP TABLE voucher_numbers")
con.execute("DROP TABLE voucher_series")
con.execute("ALTER TABLE payments DROP COLUMN voucher_date")
con.execute("PRAGMA user_version = 49")
audit.ensure_triggers(con)
con.commit()
con.close()

today = date.today()
THIS = today.replace(day=1)
LAST = (THIS - timedelta(days=1)).replace(day=1)
NEXT = (THIS + timedelta(days=32)).replace(day=1)
yymm = lambda d: d.strftime("%y%m")  # noqa: E731
day = lambda d, n: d.replace(day=n).isoformat()  # noqa: E731


def old_pay(desc, due, paid=None, eid=None, direction="out"):
    eid = eid or EXV
    return run("""INSERT INTO payments (entity_id, month, category, description, amount, due_date, paid_date, direction, created_at)
                  VALUES (?, ?, 'other', ?, 100, ?, ?, ?, ?)""", (eid, due[:7], desc, due, paid, direction, db.now()))


before = old_pay("Earlier, not paid", day(LAST, 15))
c_late = old_pay("Due late this month", day(THIS, 20))
d_first = old_pay("Due on the 5th, added first", day(THIS, 5))
e_second = old_pay("Due on the 5th, added second", day(THIS, 5))
b_paid = old_pay("Due last month, paid this month", day(LAST, 28), paid=day(THIS, 2))
f_next = old_pay("Due next month", day(NEXT, 3))
g_in = old_pay("Money in this month", day(THIS, 10), direction="in")
h_here = old_pay("Kept here, this month", day(THIS, 5), eid=EXH)
db.init()  # update 50
no = lambda pid: vouchers.number_of(db.connect(), pid)  # noqa: E731
P, N, O = f"PV{yymm(THIS)}", f"PV{yymm(NEXT)}", f"OR{yymm(THIS)}"
check("the update numbers this month's and later payments, in order of voucher date (paid, else due), then as added",
      [no(b_paid), no(d_first), no(e_second), no(c_late)] == [f"{P}-001", f"{P}-002", f"{P}-003", f"{P}-004"],
      [no(b_paid), no(d_first), no(e_second), no(c_late)])
check("...a later month and money in count on their own (PV next month, OR)", no(f_next) == f"{N}-001" and no(g_in) == f"{O}-001",
      [no(f_next), no(g_in)])
check("...an earlier payment shows no number, nor a company kept here's", no(before) is None and no(h_here) is None)
check("...the update is recorded in the audit trail as its own", q("""SELECT COUNT(*) AS n FROM audit_row r JOIN audit_tx t ON t.token = r.token
      WHERE r.tbl = 'voucher_numbers' AND r.op = 'insert' AND t.action = 'Update 50'""")[0]["n"] == 6)
check("...and the highest of each series goes into the records folder's note",
      json.loads((tmp / "voucher-numbers.json").read_text(encoding="utf-8"))["series"].get(f"{EXV}|PV|{yymm(THIS)}") == 4)
n_before = len(q("SELECT * FROM voucher_numbers"))
db.init()
check("starting again numbers nothing twice", len(q("SELECT * FROM voucher_numbers")) == n_before == 6
      and q("PRAGMA user_version")[0]["user_version"] == len(db.MIGRATIONS))

# =============================== every route numbers exactly once ===============================
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(method, path, **kw):
    return getattr(c, method)(BASE + path, headers=H, **kw)


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:500])
    return r.get_json()


M, FILED = "2027-06", "2026-09"  # a month far from today's, which the update numbered
Y = "2706"
for m in (FILED,):
    j("post", "/api/months/open", json={"entity_id": EXV, "month": m})


def given():
    return {r["payment_id"]: r for r in q("SELECT * FROM voucher_numbers WHERE cancelled_at IS NULL")}


def all_numbers():
    return q("SELECT * FROM voucher_numbers ORDER BY id")


def route(name, do):
    """Runs a route that creates payments: each payment made (an id not there before, a removed one's too) has exactly one
    number given since, and no other number was given."""
    was = {r["id"] for r in q("SELECT id FROM payments")}
    top = max([r["id"] for r in all_numbers()] or [0])
    do()
    pays = [r["id"] for r in q("SELECT id FROM payments") if r["id"] not in was]
    nums = [r for r in all_numbers() if r["id"] > top]
    one_each = pays and sorted(r["payment_id"] for r in nums) == sorted(pays) and all(r["cancelled_at"] is None for r in nums)
    check(f"{name}: each payment it makes gets exactly one number", bool(one_each), (pays, [(r["payment_id"], r["voucher_no"]) for r in nums]))
    return pays, nums


def add(desc, due=None, direction="out", eid=None, expect=200, **more):
    return j("post", "/api/payments", expect, json={"entity_id": eid or EXV, "month": M, "description": desc,
                                                    "category": "receipt" if direction == "in" else "other",
                                                    "direction": direction, "due_date": due, **more})


got = {}
pays, nums = route("Add payment", lambda: got.update(add("Stationery for January", f"{M}-08")))
check("...given when it is saved, said in the reply", got.get("voucher_no") == f"PV{Y}-001" == nums[0]["voucher_no"], got)
check("...with its voucher date: the due date", nums[0]["voucher_date"] == f"{M}-08")
pays, nums = route("Add payment with a voucher date typed in", lambda: got.update(add("Printer toner", f"{M}-20", voucher_date="2026-12-30",
                                                                                                      far_date_ok=True)))  # months away: asked first (review R5)
check("...counted in the month of the voucher date typed, not the due date's", got["voucher_no"].startswith("PV2612-")
      and nums[0]["voucher_date"] == "2026-12-30" and nums[0]["period"] == "2612", nums[0])
pays, nums = route("Add payment, paid already", lambda: got.update(add("Courier, paid", f"{M}-25", paid_date=f"{M}-09", amount=35)))
check("...its voucher date is the paid date", nums[0]["voucher_date"] == f"{M}-09" and got["voucher_no"] == f"PV{Y}-002", nums[0])
pays, nums = route("Add payment, money in", lambda: got.update(add("Rent received", f"{M}-04", direction="in")))
check("...money in is an OR, counted on its own", got["voucher_no"] == f"OR{Y}-001", got)

j("post", "/api/payees", json={"entity_id": EXV, "name": "Office Cleaning", "category": "other", "desc_template": "Office cleaning {M}",
                               "amount": 300, "amount_varies": 0, "month_offset": 0, "due_day": 12, "account_id": acct[EXV]})
cleaning = q("SELECT id FROM payees WHERE name = 'Office Cleaning'")[0]["id"]
pays, nums = route("Month set-up", lambda: j("post", "/api/months/open", json={"entity_id": EXV, "month": M}))
check("...the recurring payment set up in the month is numbered by its due date", [r["voucher_no"] for r in nums] == [f"PV{Y}-003"]
      and nums[0]["voucher_date"] == f"{M}-12", nums)
pays, nums = route("A recurring payment saved, brought into a month set up", lambda: j("post", "/api/payees", json={
    "entity_id": EXV, "name": "Security Guard", "category": "other", "desc_template": "Security {M}", "amount": 900, "amount_varies": 0,
    "month_offset": 0, "due_day": 15, "account_id": acct[EXV]}))
check("...numbered too", [r["voucher_no"] for r in nums] == [f"PV{Y}-004"], nums)
guard = q("SELECT id FROM payees WHERE name = 'Security Guard'")[0]["id"]
guard_pay = q("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (guard, M))[0]["id"]
j("delete", f"/api/payments/{guard_pay}", json={})
pays, nums = route("A recurring payment's Add to month", lambda: j("post", f"/api/payees/{guard}/add-to-month", json={"month": M}))
check("...a new number, not the one its removed payment had", [r["voucher_no"] for r in nums] == [f"PV{Y}-005"], nums)

sid = run("INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok) VALUES (?, ?, 10000, 9000, ?, 1)",
          (acct[EXV], M, db.now()))
_line = [0]


def bank_line(amount_, txn_day, desc="EXAMPLE TRANSFER"):
    _line[0] += 1
    return run("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance) VALUES (?, ?, ?, ?, ?, 0)",
               (sid, _line[0], txn_day, desc, amount_))


l1, l2, l3 = bank_line(-41, f"{M}-06"), bank_line(-52, f"{M}-07"), bank_line(63, f"{M}-11")
pays, nums = route("A bank line's Create payment", lambda: j("post", f"/api/statement-lines/{l1}",
                                                           json={"create_payment": {"description": "Parking from the bank"}}))
check("...numbered by its paid date, the line's", nums[0]["voucher_date"] == f"{M}-06" and nums[0]["voucher_no"] == f"PV{Y}-006", nums)
pays, nums = route("The review screen's Create payment", lambda: j("post", "/api/recon/apply", json={
    "entity_id": EXV, "statement_id": sid, "checked": True,
    "rows": [{"line_id": l2, "create_payment": {"description": "Tolls from the bank"}},
             {"line_id": l3, "create_payment": {"description": "Refund from the bank", "category": "receipt"}}]}))
check("...one PV and one OR", sorted(r["voucher_no"] for r in nums) == sorted([f"PV{Y}-007", f"OR{Y}-002"]), nums)


def packet(rows):
    def attrs(r):
        return " ".join('%s="%s"' % (k, v) for k, v in r.items())
    return ('<?xml version="1.0" standalone="yes"?><DATAPACKET Version="2.0"><METADATA><FIELDS/><PARAMS/></METADATA><ROWDATA>'
            + "".join("<ROW %s/>" % attrs(r) for r in rows) + "</ROWDATA></DATAPACKET>")


_key = [500]


def voucher(no_, amount, when, kind="PV", desc=None):
    _key[0] += 1
    money_in = kind == "OR"
    return {"DOCKEY": str(_key[0]), "DOCNO": no_, "DOCTYPE": kind, "DOCDATE": when.replace("-", ""), "DESCRIPTION": desc or f"PAYMENT {no_}",
            "DOCAMT": f"{amount:.2f}", "CANCELLED": "FALSE", "PAYMENTMETHODDESC": "BANK", "DR": f"{amount if money_in else 0:.2f}",
            "CR": f"{0 if money_in else amount:.2f}"}


def paste(rows):
    pre = j("post", "/api/sql/preview", json={"entity_id": EXV, "text": packet(rows)})
    return pre, lambda: j("post", "/api/sql/apply", json={"token": pre["token"], "header_row": pre["header_row"], "mapping": pre["mapping"],
                                                          "links": {}})


n0 = len(all_numbers())
pre, apply_ = paste([voucher("PV-901", 210, f"{M}-14"), voucher("PV-902", 220, f"{M}-15"), voucher("PV-903", 230, f"{M}-16"),
                     voucher("PV-904", 240, "2026-09-16")])
check("an SQL import's preview uses no number", len(all_numbers()) == n0, len(all_numbers()) - n0)
apply_()
entry = lambda doc: q("SELECT id FROM sql_entries WHERE doc_no = ? ORDER BY id DESC LIMIT 1", (doc,))[0]["id"]  # noqa: E731
pays, nums = route("An SQL entry's Create payment", lambda: j("post", f"/api/sql/entries/{entry('PV-901')}", json={"create_payment": {}}))
check("...numbered by the voucher's date, and SQL's own number stays apart, in SQL no.", nums[0]["voucher_no"] == f"PV{Y}-008"
      and q("SELECT sql_ref FROM payments WHERE id = ?", (pays[0],))[0]["sql_ref"] == "PV-901", nums)
j("post", "/api/months/close", json={"entity_id": EXV, "month": FILED, "closed": True})
n_filed = len(q("SELECT * FROM voucher_numbers WHERE period = '2609'"))
pays, nums = route("Create payments (all)", lambda: got.update(j("post", "/api/sql/entries/create-all", json={"entity_id": EXV})))
check("...the two of January numbered in order; the one of a filed month is skipped (batch 7 A3) and uses none",
      sorted(r["voucher_no"] for r in nums) == [f"PV{Y}-009", f"PV{Y}-010"] and got.get("filed")
      and len(q("SELECT * FROM voucher_numbers WHERE period = '2609'")) == n_filed, (nums, got))

# =============================== refused changes use none ===============================
n0 = len(all_numbers())
r = call("post", "/api/payments", json={"entity_id": EXV, "month": FILED, "description": "In a filed month", "category": "other",
                                         "direction": "out", "due_date": "2026-09-20"})
r2 = call("post", "/api/payments", json={"entity_id": EXV, "month": M, "description": "Bad voucher date", "category": "other",
                                          "direction": "out", "voucher_date": "2027-02-31"})
fl = bank_line(-77, f"{M}-18")
r3 = call("post", f"/api/statement-lines/{fl}", json={"create_payment": {"description": "Into a filed month", "month": FILED}})
r4 = call("post", "/api/payments", json={"entity_id": EXV, "month": M, "category": "other", "direction": "out"})
check("refused: a payment in a filed month, a voucher date that isn't one, a bank line into a filed month, no description",
      [x.status_code for x in (r, r2, r3, r4)] == [400, 400, 400, 400] and "voucher date" in r2.get_json()["error"],
      [(x.status_code, x.get_json()) for x in (r, r2, r3, r4)])
check("...and none of them used a number", len(all_numbers()) == n0)
check("...so the next one counts on", add("After the refusals", f"{M}-21")["voucher_no"] == f"PV{Y}-011")

# =============================== never changed, never given again ===============================
pid = add("Moved and changed later", f"{M}-22")["id"]
first = no(pid)
j("patch", f"/api/payments/{pid}", json={"due_date": "2027-08-05", "paid_date": "2027-08-06", "amount": 99, "sql_ref": "PV-X1"})
run("UPDATE payments SET month = '2027-08' WHERE id = ?", (pid,))
check("a number never changes: dates, month, amount or SQL no. changed", no(pid) == first == f"PV{Y}-012", no(pid))
con = db.connect()
con.arm("user", "test: try to change a number")
for sql in ("UPDATE voucher_numbers SET voucher_no = 'PV2706-999' WHERE payment_id = %d" % pid, "DELETE FROM voucher_numbers WHERE payment_id = %d" % pid):
    try:
        con.execute(sql)
        refused = False
    except sqlite3.DatabaseError as x:
        refused = "voucher number" in str(x)
    check(f"...refused in the records themselves: {sql.split()[0]}", refused)
con.rollback()
con.close()

top = q("SELECT MAX(id) AS m FROM payments")[0]["m"]
last = j("delete", f"/api/payments/{top}", json={})
reused = add("Takes the removed one's id", f"{M}-23")
gone = q("SELECT * FROM voucher_numbers WHERE payment_id = ? ORDER BY id", (top,))
check("(SQLite gave the removed payment's id to the new one)", reused["id"] == top, reused)
check("Remove: the number is cancelled, kept with what the payment was and why",
      gone[0]["cancelled_at"] and gone[0]["cancel_reason"] == "Removed: Remove this payment" and gone[0]["was_description"] == "Moved and changed later"
      and gone[0]["was_amount"] == 99 and gone[0]["was_paid_date"] == "2027-08-06", gone[0])
check("...the new payment with that id gets a new number, not the cancelled one", reused["voucher_no"] == f"PV{Y}-013"
      and no(top) == f"PV{Y}-013" and len(gone) == 2 and gone[1]["cancelled_at"] is None, gone)

und = add("Added by mistake", f"{M}-24")
r = j("post", "/api/undo", json={"offers": und["undo"]["offers"]})
u = q("SELECT * FROM voucher_numbers WHERE payment_id = ? AND voucher_no = ?", (und["id"], und["voucher_no"]))
check("Undo of the add: the payment is taken off and its number cancelled, saying so",
      not q("SELECT 1 FROM payments WHERE id = ?", (und["id"],)) and u and u[0]["cancelled_at"]
      and u[0]["cancel_reason"] == "Removed: Undo of the payment added", (r, u))
check("...the next payment never gets it again", add("After the undo", f"{M}-24")["voucher_no"] == f"PV{Y}-015")
to_month = q("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (cleaning, M))[0]["id"]
from_line = q("SELECT payment_id FROM statement_lines WHERE id = ?", (l1,))[0]["payment_id"]
line_no = no(from_line)
j("post", f"/api/statement-lines/{l1}", json={"payment_id": None})
from_sql = q("SELECT payment_id FROM sql_entries WHERE id = ?", (entry("PV-901"),))[0]["payment_id"]
sql_no = no(from_sql)
j("post", f"/api/sql/entries/{entry('PV-901')}/unlink", json={})
why = {r["voucher_no"]: r["cancel_reason"] for r in q("SELECT * FROM voucher_numbers WHERE cancelled_at IS NOT NULL")}
check("a payment removed with its bank line or SQL entry: its number cancelled, saying which",
      why.get(line_no) == "Removed: the bank line it was made from was undone"
      and why.get(sql_no) == "Removed: the SQL entry it was made from (PV-901) was unlinked", why)
run("DELETE FROM payments WHERE id = ?", (to_month,))  # removed some other way: the records still cancel it
check("...and a payment removed any other way too", q("SELECT cancel_reason FROM voucher_numbers WHERE payment_id = ? ORDER BY id DESC LIMIT 1",
                                                     (to_month,))[0]["cancel_reason"] == vouchers.GONE)
dup = q("""SELECT entity_id, kind, period, seq, COUNT(*) AS n FROM voucher_numbers GROUP BY 1, 2, 3, 4 HAVING n > 1""")
check("no number was ever given twice", not dup, dup)

# =============================== the series ===============================
run("UPDATE voucher_series SET last_no = 998 WHERE entity_id = ? AND kind = 'PV' AND period = ?", (EXV, Y))
check("three digits, growing past 999 without breaking", [add(f"Many {i}", f"{M}-26")["voucher_no"] for i in range(2)]
      == [f"PV{Y}-999", f"PV{Y}-1000"])
check("the likely next number for Add payment, and none for a company kept here",
      j("get", f"/api/vouchers/next?entity={EXV}&direction=out&date={M}-27")["number"] == f"PV{Y}-1001"
      and j("get", f"/api/vouchers/next?entity={EXV}&direction=in&date=2027-07-01")["number"] == "OR2707-001"
      and j("get", f"/api/vouchers/next?entity={EXH}&direction=out&date={M}-27")["number"] is None)
here = j("post", "/api/payments", json={"entity_id": EXH, "month": M, "description": "Kept here bill", "category": "other",
                                         "direction": "out", "due_date": f"{M}-05", "voucher_date": f"{M}-05"})
check("a company kept here gets no number", "voucher_no" not in here and no(here["id"]) is None
      and q("SELECT voucher_date FROM payments WHERE id = ?", (here["id"],))[0]["voucher_date"] is None)

# =============================== a restored backup never gives a number twice ===============================
backup = tmp / "backups" / "records-copy.db"
src, dst = sqlite3.connect(config.DB_PATH), sqlite3.connect(backup)
src.backup(dst)
dst.close()
src.close()
after_copy = [add(f"After the copy {i}", f"{M}-27")["voucher_no"] for i in range(2)]
src, dst = sqlite3.connect(backup), sqlite3.connect(config.DB_PATH)
src.backup(dst)  # the backup put back over records.db
dst.close()
src.close()
check("(the restored records are behind: their last number is lower)",
      q("SELECT last_no FROM voucher_series WHERE entity_id = ? AND kind = 'PV' AND period = ?", (EXV, Y))[0]["last_no"] == 1000)
db.init()
check("start-up counts on from the records folder's note, and says so",
      q("SELECT last_no FROM voucher_series WHERE entity_id = ? AND kind = 'PV' AND period = ?", (EXV, Y))[0]["last_no"] == 1002
      and q("SELECT 1 FROM activity WHERE what LIKE 'Voucher numbers: % count on from the records folder%'"))
check("...so the next payment never gets a number given before the backup was restored",
      after_copy == [f"PV{Y}-1001", f"PV{Y}-1002"] and add("After the restore", f"{M}-28")["voucher_no"] == f"PV{Y}-1003")
(tmp / "voucher-numbers.json").unlink()
vouchers.forget_file()
check("a missing note stops nothing: the records still count on", add("Without the note", f"{M}-28")["voucher_no"] == f"PV{Y}-1004"
      and json.loads((tmp / "voucher-numbers.json").read_text(encoding="utf-8"))["series"][f"{EXV}|PV|{Y}"] == 1004)


# =============================== where it shows ===============================
month = j("get", f"/api/month?entity={EXV}&month={M}")
by_desc = {p["description"]: p for p in month["payments"]}
check("the month gives each payment its number", by_desc["Stationery for January"]["voucher_no"] == f"PV{Y}-001")
found = j("get", f"/api/search?q=PV{Y}-002&entity_id={EXV}")
rows = [r for g in found["groups"] for r in g.get("rows", [])]
check("search finds a payment by our number, first", [r.get("title") for r in rows][:1] == ["Courier, paid"], json.dumps(found)[:600])
found = j("get", f"/api/search?q=35&entity_id={EXV}")
rows = [r for g in found["groups"] for r in g.get("rows", [])]
check("...never by an amount word its digits hold (it finds the payment of RM 35.00 only)",
      [r.get("title") for r in rows if r["kind"] == "payment"] == ["Courier, paid"], [r.get("title") for r in rows])
r = call("get", f"/api/export/month.xlsx?entity_id={EXV}&month={M}")
wb = load_workbook(io.BytesIO(r.data)) if r.status_code == 200 else None
head = [x.value for x in wb["Payments"][1]] if wb else []
check("the month's Excel: Our no. beside SQL no. on the Payments sheet", head[9:11] == ["Our no.", "SQL no."], head)
prow = [row for row in wb["Payments"].iter_rows(min_row=2, values_only=True) if row[1] == "Stationery for January"] if wb else []
check("...with the payment's number", prow and prow[0][9] == f"PV{Y}-001", prow)
vs = list(wb["Voucher numbers"].iter_rows(min_row=2, values_only=True)) if wb and "Voucher numbers" in wb.sheetnames else []
cancelled = [x for x in vs if x[2] == "Cancelled"]
check("...and a sheet of every number of the month, the cancelled ones with what they were and why",
      len(vs) == len(q("SELECT * FROM voucher_numbers WHERE entity_id = ? AND period = ?", (EXV, Y)))
      and any(x[0] == f"PV{Y}-012" and x[3] == "Moved and changed later" and x[12] == "Removed: Remove this payment" for x in cancelled)
      and any(x[2] == "Given" and x[0] == f"PV{Y}-001" for x in vs), cancelled[:3])
r = call("get", f"/api/export/month.xlsx?entity_id={EXH}&month={M}")
wbh = load_workbook(io.BytesIO(r.data))
check("...a company kept here's report is as before", "Voucher numbers" not in wbh.sheetnames
      and "Our no." not in [x.value for x in wbh["Payments"][1]])
check("our number is never written into SQL no.", not q("SELECT 1 FROM payments p JOIN voucher_numbers v ON v.payment_id = p.id "
                                                         "WHERE p.sql_ref = v.voucher_no"))

# the register and the dialog, drawn by the page itself
fx = tmp / "fixture.json"
fx.write_text(json.dumps({"exv": EXV, "month": M, "pay": by_desc["Courier, paid"]["id"], "routes": {
    "/api/meta": j("get", "/api/meta"), f"/api/month?entity={EXV}&month={M}": month,
    f"/api/next?entity_id={EXV}": j("get", f"/api/next?entity_id={EXV}"),
    f"/api/vouchers/next?entity={EXV}&direction=out&date={M}-27": j("get", f"/api/vouchers/next?entity={EXV}&direction=out&date={M}-27"),
    f"/api/vouchers/next?entity={EXV}&direction=in&date={M}-27": j("get", f"/api/vouchers/next?entity={EXV}&direction=in&date={M}-27")}}),
              encoding="utf-8")
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, posts = [];
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, classList: { add() {}, remove() {} },
  setAttribute() {}, getAttribute() { return null; }, focus() {}, scrollIntoView() {}, remove() { delete els[id]; }, querySelectorAll() { return []; },
  querySelector() { return null; }, addEventListener() {}, contains() { return false; }, validity: { valid: true } };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, addEventListener() {}, activeElement: null };
async function fetch(path, init = {}) {
  if (init.method && init.method !== "GET") { posts.push([path, JSON.parse(init.body)]); return { ok: true, status: 200, json: async () => ({ id: 9999, voucher_no: "PV2706-1005" }) }; }
  const r = fx.routes[path];
  if (r === undefined) return { ok: false, status: 404, json: async () => ({ error: "not stubbed: " + path }) };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(r)) };
}
class FixedDate extends Date { constructor(...a) { if (a.length) super(...a); else super(2027, 5, 27, 10, 0, 0); } static now() { return new FixedDate().getTime(); } }
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, Date: FixedDate,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: {} });
const run = code => vm.runInContext(code, ctx);
const pause = () => new Promise(r => setTimeout(r, 30));
const out = {};
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await pause();
  run(`state.view = "entity"; state.entity = ${fx.exv}; state.month = "${fx.month}"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} }; state.reg = null`);
  await run("render()");
  run("regState().shown = 500; regPaint()");
  out.reg = el("regPanel").innerHTML;
  run(`openPayment(${fx.pay})`); out.dialog = el("drawer").innerHTML;
  // a voucher no. is never broken at its hyphen: in a sentence (a toast, a note), a search result (its title, part of it bolded, and its line under)
  out.nb = run(`escNb("Paid as PV2612-003 on 2026-12-11, SQL's PV-00123/7 and e-Invoice <x>")`);
  out.cp = run(`CP.q = "2612-0"; cpRowHtml({ kind: "action", title: "Courier PV2612-003", sub: "RM 10.00 · PV-00123", glyph: "search" }, 5)`);
  await run("closeDrawer(true)");
  await run("addPaymentDrawer()"); await pause();
  out.np = el("drawer").innerHTML; out.vno = el("np-vno").innerHTML; out.vdate = el("ap-vdate").value; out.shown = !el("np-vdate-f").hidden;
  el("ap-desc").value = "A made-up bill"; el("ap-cat").value = run("npDefault('out')");
  el("ap-vdate").value = fx.month + "-27";
  await run("npSave()"); out.posted = posts.filter(p => p[0] === "/api/payments").map(p => p[1]);
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
res = subprocess.run([shutil.which("node"), str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True,
                     encoding="utf-8", timeout=120)
o = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
check("the page script ran", o is not None, res.stderr[-800:])
if o:
    pay = by_desc["Courier, paid"]
    row = o["reg"].split(f'id="pay-{pay["id"]}"')[1].split("</tr>")[0] if f'id="pay-{pay["id"]}"' in o["reg"] else ""
    check("the register shows Our no. on the payment's row, never broken over two lines at the number's hyphen",
          f'<span class="nb">Our no. <b>PV{Y}-002</b></span>' in row, row[:400])
    check("the payment dialog shows Our no. beside SQL no.", "Our no.</span>" in o["dialog"] and f">PV{Y}-002</output>" in o["dialog"] and 'class="pd-vno nb"' in o["dialog"]
          and ">SQL no.</span>" in o["dialog"], o["dialog"][:300])
    check("Add payment shows the voucher date, filled with the due date or today, and the likely next number",
          o["shown"] and 'id="ap-vdate"' in o["np"] and o["vdate"] == f"{M}-27" and o["vno"] == f'<span class="nb">PV{Y}-1005</span>, given when you save.', (o["vno"], o["vdate"]))
    check("a voucher no. or date in a sentence is kept whole, words and other text left as they were",
          o["nb"] == ('Paid as <span class="nb">PV2612-003</span> on <span class="nb">2026-12-11</span>, SQL&#39;s '
                      '<span class="nb">PV-00123/7</span> and e-Invoice &lt;x&gt;'), o["nb"])
    check("...in a search result, also with only part of the number bolded",
          '<span class="cp-title">Courier <span class="nb">PV<b>2612-0</b>03</span></span>' in o["cp"]
          and '<span class="cp-sub">RM 10.00 · <span class="nb">PV-00123</span></span>' in o["cp"], o["cp"])
    css = (Path(__file__).resolve().parents[1] / "static" / "app.css").read_text(encoding="utf-8")
    check("...and the style keeps it on one line", ".nb, .pd-vno { white-space: nowrap; }" in css)
    check("...and sends the voucher date with the payment", o["posted"] and o["posted"][0].get("voucher_date") == f"{M}-27", o["posted"])

# =============================== a copy from before the update, put back ===============================
# A copy saved before update 50 (the one start-up saves before updating), holding a payment the newer records don't, put back
# over records that have given numbers since: update 50 numbers its payments again, counting on from the note, never from 001.
pre50 = tmp / "backups" / "records-before-update-test.db"
src, dst = sqlite3.connect(config.DB_PATH), sqlite3.connect(pre50)
src.backup(dst)
dst.close()
src.close()
db.DB_PATH = pre50
con = db.connect()
con.arm("migration", "test: a copy saved before update 50")
audit.drop_triggers(con)
for name in vouchers.TRIGGERS:
    con.execute(f"DROP TRIGGER IF EXISTS {name}")
con.execute("DROP TABLE voucher_numbers")
con.execute("DROP TABLE voucher_series")
con.execute("ALTER TABLE payments DROP COLUMN voucher_date")
con.execute("""INSERT INTO payments (entity_id, month, category, description, amount, due_date, direction, created_at)
               VALUES (?, ?, 'other', 'Only in the old copy', 70, ?, 'out', ?)""", (EXV, M, f"{M}-01", db.now()))
con.execute("PRAGMA user_version = 49")
audit.ensure_triggers(con)
con.commit()
con.close()
db.DB_PATH = config.DB_PATH
live_after = [add(f"Given after the old copy {i}", f"{M}-02")["voucher_no"] for i in range(2)]
given_before = {r["voucher_no"] for r in all_numbers()}
src, dst = sqlite3.connect(pre50), sqlite3.connect(config.DB_PATH)
src.backup(dst)  # the copy from before update 50 put back over records.db
dst.close()
src.close()
vouchers.forget_file()
db.init()  # updates 50 and 51 run again on it
again = [r["voucher_no"] for r in all_numbers()]
check("a copy from before update 50 put back: its payments are numbered again, never with a number given before",
      again and len(again) == len(set(again)) and not (set(again) & given_before), sorted(set(again) & given_before)[:8])
check("...counted on from the records folder's note", q("SELECT voucher_no FROM voucher_numbers v JOIN payments p ON p.id = v.payment_id "
      "WHERE p.description = 'Only in the old copy'")[0]["voucher_no"] > live_after[-1] >= f"PV{Y}-1006", live_after)
nxt = add("After the old copy came back", f"{M}-28")["voucher_no"]
check("...and the next payment's number was never given either", nxt not in given_before and nxt not in again, nxt)

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "voucher_numbers_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
