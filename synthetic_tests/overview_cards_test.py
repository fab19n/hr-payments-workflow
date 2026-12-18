"""Slice 1: the Overview's 13 cards (hrp/overview.py, GET /api/overview/<card>) and the page that draws them
(static/js/pages/overview.js), on made-up records only.

Three made-up companies: one kept in SQL Account with a month of payments, a bank statement, a stored budget and SQL books
(customers and suppliers, sales and expenses), one kept here whose month is filed, and one kept in SQL Account with nothing
fetched and its month before the first month tracked. The server part checks each card's figures against what the records
hold (worked out by hand here, or read from the page the card links to: the month's checklist, the Budget), the Customers
overdue rules (only balances older than 30 days count, balances brought forward from before tracking shown apart as Before
tracking), the empty and out-of-date states, that a card that fails leaves the others answering, and the "Never on the
Overview" list: no pay figure, IC or registration number, bank account number, bank details or address in any card's answer
or in Recent activity.

The page part runs the page script in Node against a small stand-in for the page, with the server's answers (and made-up
ones): the page's order (heading, Next up, the Needs attention strip, Payments, Accounting, HR), each card's link, company
row and Needs attention counter opening its page (Customers overdue and Suppliers due open Customers and suppliers filtered
as they count, slice 7), the HR cards and Requests waiting with no link and their section hidden unless one has something to
show or failed, Paid without approval hidden, one card that can't load saying "Could not load, try again" while the others
show (and Try again reading that card alone), the Accounting cards with nothing to show listed together once all four have
answered (never one still loading or failed), the company rows with All companies and Show all for more than 5, Due and
overdue with only pay overdue and the line saying what its amounts leave out, the strip with nothing to do, filed months and
counters, one company's Overview, a company with nothing yet, the rollover banner counting the rows of the company it names,
Recent activity and How a payment is completed gone from the page, and Add a payment asking which company from the Overview.

Run: .venv\\Scripts\\python -m synthetic_tests.overview_cards_test
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-overview-cards-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db, ledger, nextup  # noqa: E402
from hrp import overview as ov  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

ACCT_NO, BANK_DETAILS, REG_NO, ADDRESS = "000-555-1234", "Example Bank 9988776655", "200101012345", "12 Example Road, Test Town"
SALARY = 98765.43
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXA", "name": "Example Alpha Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": ACCT_NO}]},
    {"code": "EXH", "name": "Example Here Trading", "uses_sql": False, "accounts": [{"label": "Current", "bank": "Example Bank", "number": "000-202"}]},
    {"code": "EXN", "name": "Example New Sdn Bhd", "accounts": [{"label": "Operating", "bank": "Example Bank", "number": "000-303"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail:
            print("     " + str(detail)[:900])


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(method, path, **kw):
    return getattr(c, method)(BASE + path, headers=H, **kw)


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:500])
    return r.get_json()


def write(why, *statements):
    con = db.connect()
    con.arm("user", f"test: {why}")
    try:
        for sql, args in statements:
            con.execute(sql, args)
        con.commit()
    finally:
        con.disarm()
        con.close()


def S(rm):
    return int(round(rm * 100))


meta = j("get", "/api/meta")
ids = {e["code"]: e["id"] for e in meta["entities"]}
EXA, EXH, EXN = ids["EXA"], ids["EXH"], ids["EXN"]
acct = {e["code"]: e["accounts"][0]["id"] for e in meta["entities"]}
M, TODAY = "2026-10", date(2026, 11, 20)

# ---------- the records ----------
j("post", "/api/setup/checklist", json={"action": "add", "entity_id": EXA, "from_month": M,
                                         "fields": {"completion": "hand", "title": "File the portal receipt", "detail": "", "due_offset": 0, "due_day": 20, "docs": ["portal"]}})
for e in (EXA, EXH):
    j("post", "/api/months/open", json={"entity_id": e, "month": M})
j("post", "/api/months/open", json={"entity_id": EXA, "month": "2026-11"})
write("the first month tracked, an address and a registration number",
      ("UPDATE entities SET first_month = '2026-11' WHERE id = ?", (EXN,)),
      ("UPDATE entities SET address = ?, old_reg_no = ? WHERE id = ?", (ADDRESS, REG_NO, EXA)),
      ("INSERT INTO payees (entity_id, name, category, desc_template, amount, bank_details, active) VALUES (?, 'Test Payee', 'other', 'Test Payee', 10, ?, 0)",
       (EXA, BANK_DETAILS)))
# Two people on each company's payroll (a payroll check of each month, made up and written as seed data so Recent activity
# leaves it out): its EPF, SOCSO and PCB are not one person's deductions, so their amounts show (a one-person company's
# don't: owner, 18 December, one_person_statutory_test).
con = db.connect()
con.arm("seed", "test: two people on each payroll")
for e in (EXA, EXH, EXN):
    for m in ("2026-09", "2026-10", "2026-11", "2026-12"):
        con.execute("""INSERT INTO payroll_checks (entity_id, month, filename, checked_at, workbook_month, to_fix, to_check, notes,
                       to_pay_sen, report) VALUES (?, ?, 'sample.xlsx', ?, ?, 0, 0, 0, 0, ?)""",
                    (e, m, db.now(), m, json.dumps({"pay": {"people": [{"name": "One"}, {"name": "Two"}]}})))
con.commit()
con.disarm()
con.close()


def pay(eid, desc, cat, amount, due, paid=None):
    body = {"entity_id": eid, "month": M, "description": desc, "category": cat, "amount": amount,
            "account_id": acct["EXA" if eid == EXA else "EXH"], "due_date": due, "paid_date": paid}
    return j("post", "/api/payments", json=body)["id"]


lease = pay(EXA, "Office lease - test", "other", 1200, "2026-10-05", "2026-10-05")
j("patch", f"/api/payments/{lease}", json={"sql_ref": "PV-TEST-001"})
internet = pay(EXA, "Internet - test", "utility", 200, "2026-10-20", "2026-10-20")
water = pay(EXA, "Water bill - test", "utility", 45, "2026-10-20")
cleaning = pay(EXA, "Cleaning service - test", "other", 300, "2026-11-18")
salary = pay(EXA, "Salaries - test", "salary", SALARY, "2026-11-19")
kwsp = pay(EXA, "KWSP", "statutory", 1500, "2026-11-15")
courier = pay(EXA, "Courier - test", "other", 85.5, "2026-11-25")
printer = pay(EXA, "Printer lease - test", "other", 410, "2026-12-10")
here_bill = pay(EXH, "Electricity - test", "utility", 60, "2026-11-10")
# EXN, tracked from November: a salary is all it has to pay (one person's pay), and a director's fee paid in part.
NPAY, NDIR = 4321.09, 2650
j("post", "/api/months/open", json={"entity_id": EXN, "month": "2026-11"})
n_salary = j("post", "/api/payments", json={"entity_id": EXN, "month": "2026-11", "description": "Salary - Test Payee", "category": "salary",
                                            "amount": NPAY, "account_id": acct["EXN"], "due_date": "2026-11-15"})["id"]
n_dir = j("post", "/api/payments", json={"entity_id": EXN, "month": "2026-11", "description": "Director fee - Test Payee", "category": "director",
                                         "amount": NDIR, "account_id": acct["EXN"], "due_date": "2026-11-05", "paid_date": "2026-11-05"})["id"]
j("post", "/api/budget/setup", json={"entity_id": EXN, "month": "2026-11"})
j("post", "/api/budget/header", json={"entity_id": EXN, "month": "2026-11", "balance": 1000, "as_at": "2026-11-20"})
j("post", "/api/months/close", json={"entity_id": EXH, "month": M, "closed": True})

# The October statement of EXA's Main account: the lease's line, a receipt not explained, part of the internet bill.
con = db.connect()
con.arm("import", "test: a bank statement")
sid = con.execute("""INSERT INTO statements (account_id, month, statement_date, opening, closing, imported_at, check_ok)
                     VALUES (?, ?, '2026-10-31', 50000, 53650, ?, 1)""", (acct["EXA"], M, db.now())).lastrowid
for n, (day, desc, amt, pid, status, bal) in enumerate((("2026-10-05", "LEASE", -1200, lease, "matched", 48800),
                                                       ("2026-10-12", "RECEIPT", 5000, None, "unmatched", 53800),
                                                       ("2026-10-20", "INTERNET", -150, internet, "matched", 53650)), 1):
    con.execute("""INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (sid, n, day, desc, amt, bal, pid, status))
# EXN's November statement: part of the director's fee went out.
nsid = con.execute("""INSERT INTO statements (account_id, month, statement_date, opening, closing, imported_at, check_ok)
                      VALUES (?, '2026-11', '2026-11-30', 20000, 19000, ?, 1)""", (acct["EXN"], db.now())).lastrowid
con.execute("""INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status)
               VALUES (?, 1, '2026-11-05', 'TRANSFER', -1000, 19000, ?, 'matched')""", (nsid, n_dir))
con.commit()
con.disarm()
con.close()
j("post", "/api/budget/setup", json={"entity_id": EXA, "month": M})
j("post", "/api/budget/header", json={"entity_id": EXA, "month": M, "balance": 60000, "as_at": "2026-11-20"})

# SQL's books for EXA: a trial balance at 1 January, sales, a receipt, expenses, purchases; data to 17 November.
CHART = [("100-0000", "SHARE CAPITAL", "equity", None, "CP"), ("150-0000", "RETAINED EARNINGS", "equity", None, "RE"),
         ("300-0000", "TRADE DEBTORS", "asset", "debtor_control", "CA"), ("310-1000", "BANK-EXAMPLE 0001", "asset", "bank", "CA"),
         ("400-0000", "TRADE CREDITORS", "liability", "creditor_control", "CL"), ("500-0000", "SALES", "income", None, "SL"),
         ("600-0000", "PURCHASES", "expense", None, "CO"), ("610-0000", "RENT", "expense", None, "EP")]
write("the made-up chart", *[("INSERT INTO gl_accounts (entity_id, code, name, type, special, sql_type) VALUES (?, ?, ?, ?, ?, ?)", (EXA, *a)) for a in CHART],
      ("UPDATE entities SET fy_start = 1 WHERE id = ?", (EXA,)))
con = db.connect()
con.arm("import", "test: the SQL documents")
imp = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'x.xlsx', ?, 0, 0)", (EXA, db.now())).lastrowid
tb = ledger.new_batch(con, EXA, origin="sql", report="trial_balance", sql_import_id=imp, file_name="tb.xlsx", period_from="2026-01-01", period_to="2026-11-17")
ledger.put_openings(con, EXA, tb, "2026-01-01", "sql_tb", [{"code": "300-0000", "dr_sen": S(4000), "cr_sen": 0}, {"code": "310-1000", "dr_sen": S(50000), "cr_sen": 0},
                                                           {"code": "400-0000", "dr_sen": 0, "cr_sen": S(3000)}, {"code": "100-0000", "dr_sen": 0, "cr_sen": S(51000)}], True)
jb = ledger.new_batch(con, EXA, origin="sql", report="journal", sql_import_id=imp, file_name="jot.xlsx", period_from="2026-01-01",
                      period_to="2026-11-17", period_source="printed", sections=[{"label": "Sales Journal", "book": "sales"}])


def doc(no, d, book, lines):
    ledger.put_document(con, EXA, jb, {"doc_no": no, "doc_date": d, "book": book, "lines": [
        {"code": x[0], "dr_sen": S(x[1]), "cr_sen": S(x[2]), "name": None} for x in lines]})


doc("IV-0301", "2026-03-10", "sales", [("300-A0003", 2000, 0), ("500-0000", 0, 2000)])
doc("OR-0320", "2026-03-20", "bank", [("310-1000", 2000, 0), ("300-A0003", 0, 2000)])
doc("IV-0901", "2026-09-01", "sales", [("300-A0001", 3000, 0), ("500-0000", 0, 3000)])
doc("PI-0915", "2026-09-15", "purchase", [("600-0000", 900, 0), ("400-S0001", 0, 900)])
doc("OR-1001", "2026-10-01", "bank", [("310-1000", 1000, 0), ("300-A0001", 0, 1000)])
doc("JV-1010", "2026-10-10", "general", [("610-0000", 1200, 0), ("310-1000", 0, 1200)])
doc("IV-1015", "2026-10-15", "sales", [("300-A0002", 700, 0), ("500-0000", 0, 700)])
doc("IV-1025", "2026-10-25", "sales", [("300-A0001", 2000, 0), ("500-0000", 0, 2000)])
doc("PI-1101", "2026-11-01", "purchase", [("600-0000", 600, 0), ("400-S0001", 0, 600)])
doc("PI-1115", "2026-11-15", "purchase", [("600-0000", 500, 0), ("400-S0001", 0, 500)])
ledger.finish_batch(con, jb)
con.commit()
con.disarm()
con.close()


def card(name, eid, month=M, today=TODAY):
    with db.connect() as r:
        got = ov.card(r, name, month, eid, today)
    return got["companies"][0] if eid else got


month = j("get", f"/api/month?entity={EXA}&month={M}")
here = j("get", f"/api/month?entity={EXH}&month={M}")

# ---------- Needs attention ----------
a = card("attention", EXA)
missing = sum(1 for t in month["tasks"] if t["missing"] and not t["waiting"])
# review R12: past due is every payment not paid yet past its due date (the water bill not on the statement, the cleaning
# and the salary still waiting for their record, KWSP past the legal deadline), not only those with a red word
check("Needs attention counts past due (every payment not paid past its due date), part paid, lines to explain, not in SQL",
      (a["past_due"], a["part_paid"], a["to_explain"], a["not_in_sql"]) == (4, 1, 1, 1), a)
check("...and the checklist items whose documents are missing, as the Monthly checklist's Missing documents filter lists them",
      a["docs_missing"] == missing and missing >= 1, (a["docs_missing"], missing))
h = card("attention", EXH)
check("a month filed counts nothing, and a company kept here has no Not in SQL counter",
      h["filed"] and h["not_in_sql"] is None and all(not h[k] for k in ("past_due", "part_paid", "docs_missing", "to_explain")), h)
n = card("attention", EXN)
check("a month before the first month tracked counts only the lines to explain", n["before_tracking"] and n["past_due"] == 0 and n["to_explain"] == 0, n)

# ---------- Checklist ----------
cl = card("checklist", EXA)
T = [t for t in month["tasks"] if not t["waiting"]]
check("Checklist: items done of the month's total, as the Monthly checklist counts them",
      (cl["done"], cl["total"]) == (sum(t["done"] for t in T), len(T)) and cl["total"] > 0 and not cl.get("empty"), cl)
ch = card("checklist", EXH)
check("...a filed month says when it was filed", ch["filed_at"] == here["closed_at"] and ch["total"] == len([t for t in here["tasks"] if not t["waiting"]]), ch)
cn = card("checklist", EXN)
check("...no checklist: 'No checklist for this month yet', with the first month tracked",
      cn["empty"] == "No checklist for this month yet" and cn["tracked_from"] == "2026-11", cn)

# ---------- Due and overdue ----------
d = card("due", EXA)
check("Due and overdue counts from today: payments not paid that are overdue (with what is still to pay)",
      d["overdue"]["n"] == 4 and d["overdue"]["sums"] == {"MYR": round(45 + 300 + 1500, 2)}, d)
check("...the salary among them counted, never added to the amounts", d["overdue"]["pay_n"] == 1 and d["soon"]["pay_n"] == 0, d)
check("...and those due in the next 7 days (later ones left out)", d["soon"] == {"n": 1, "sums": {"MYR": 85.5}, "pay_n": 0, "zakat_n": 0, "person_n": 0} and d["days"] == 7, d)
check("...its link opens the month of the oldest of them", d["link_month"] == M, d)
dh = card("due", EXH)
check("...a filed month's payments are not counted", dh["overdue"]["n"] == 0 and dh["soon"]["n"] == 0, dh)
dn = card("due", EXN)
check("...when the only payment overdue is a salary, the card counts it and shows no amount at all (one person's pay)",
      dn["overdue"] == {"n": 1, "sums": {}, "pay_n": 1, "zakat_n": 0, "person_n": 0} and str(NPAY) not in json.dumps(dn), dn)
fn = card("funds", EXN, "2026-11")
check("Still to pay excluding pay: with pay alone left to pay, the card still gives its figure (nothing: no bill left), never the pay",
      fn.get("bills_to_pay") == 0 and fn["set_up"] is True and not {"pay_hidden", "funds", "still_to_pay", "balance", "bank", "empty"} & set(fn)
      and not ({str(NPAY), f"{NPAY:,.2f}"} & set(re.findall(r"[\d,.]+", json.dumps(fn)))), fn)
fa = card("funds", EXA)
bud_now = j("get", f"/api/budget?entity={EXA}&month={M}")
check("...with other bills to pay beside the pay it is the bills only: the Budget's total less the salary, which is in no figure of it",
      fa["bills_to_pay"] == round(bud_now["totals"]["MYR"] - SALARY, 2) and fa["bills_to_pay"] > 0
      and not ({str(SALARY), f"{SALARY:,.2f}", str(bud_now["totals"]["MYR"])} & set(re.findall(r"[\d,.]+", json.dumps(fa)))), (fa, bud_now["totals"]))


@contextmanager
def salary_paid():
    """EXA's salary paid before the budget's balance date, so the funds card has figures to give; then not paid again."""
    write("the salary paid", ("UPDATE payments SET paid_date = '2026-11-19' WHERE id = ?", (salary,)))
    try:
        yield
    finally:
        write("the salary not paid, as before", ("UPDATE payments SET paid_date = NULL WHERE id = ?", (salary,)))



# ---------- Still to pay, excluding pay (the funds card) ----------
with salary_paid():
    f = card("funds", EXA)
    bud = j("get", f"/api/budget?entity={EXA}&month={M}")
check("Still to pay excluding pay: with the salary paid the figure is the Budget's still to pay (bills and statutory only left), on its balance date",
      f["bills_to_pay"] == round(bud["totals"]["MYR"], 2) and f["as_at"] == "2026-11-20" and f["set_up"] and f["stored"], (f, bud["totals"]))
check("...and the same figure while the salary is still to pay: paying it changes nothing in the card",
      fa["bills_to_pay"] == f["bills_to_pay"] and fa["as_at"] == f["as_at"], (fa, f))
check("...no total with pay, no shortfall or funds to request, no balance and no bank in it",
      not {"funds", "still_to_pay", "balance", "bank", "pay_hidden", "empty"} & set(f), f)
fh = card("funds", EXH)
check("...a company with no balance entered gives its figure all the same (no balance is used)",
      fh["set_up"] and isinstance(fh["bills_to_pay"], float | int) and "empty" not in fh, fh)
check("...a month not set up says so, naming the month and where to set it up (review R55)", card("funds", EXN)["empty"] == f"{db.month_label(M)} isn't set up yet: set it up on the Monthly checklist to see what is still to pay")
check("Paid without approval on file stays hidden", card("unapproved", EXA) == {**card("unapproved", EXA), "hidden": True})

# ---------- Bank ----------
b = card("bank", EXA)
check("Bank: each account's balance at its latest statement line, with its date, by its label",
      b["accounts"] == [{"label": "Main", "currency": "MYR", "balance": 53650, "date": "2026-10-20"}], b)
check("...the month's money in and out", b["totals"] == {"MYR": {"balance": 53650, "in": 5000, "out": 1350}} and not b["stale"], b)
check("...no statement: 'No statement imported for <month>'", card("bank", EXA, "2026-11")["empty"] == "No statement imported for November 2026")
write("a statement that stops early", ("UPDATE statements SET statement_date = NULL WHERE id = ?", (sid,)))
check("...one that stops before the month's end, days ago, is out of date ('Statement runs to')",
      card("bank", EXA)["stale"] and card("bank", EXA)["runs_to"] == "2026-10-20")
write("the statement's date back", ("UPDATE statements SET statement_date = '2026-10-31' WHERE id = ?", (sid,)))

# ---------- Profit or loss ----------
p = card("pl", EXA)
check("Profit or loss: the month (sales 2,700 less rent 1,200) and the financial year to the month's end",
      p["month_sen"] == S(1500) and p["ytd_sen"] == S(7700 - 2100) and p["fy_start"] == "2026-01-01" and p["sql_to"] == "2026-11-17", p)
check("...a month SQL's data covers is not out of date", p["stale"] is False)
pn = card("pl", EXA, "2026-11", date(2026, 11, 25))
check("...a month it stops in, more than 3 days ago, is ('SQL data runs to ..., fetch again')", pn["stale"] and pn["upto"] == "2026-11-17", pn)
check("...a company kept here: 'No books yet'; one with nothing fetched: 'Nothing fetched from SQL yet'",
      card("pl", EXH)["empty"] == "No books yet" and card("pl", EXN)["empty"] == "Nothing fetched from SQL yet")

# ---------- Customers overdue: older than 30 days, brought forward apart as Before tracking ----------
cu = card("customers", EXA)
check("Customers overdue counts only what is older than 30 days (61-90: 2,000 of IV-0901 after the receipt; 31-60: IV-1015's 700)",
      cu["overdue_sen"] == S(2700) and cu["overdue_count"] == 2, cu)
check("...an invoice of 26 days is not overdue, and a customer settled in full not listed", cu["count"] == 3, cu)
check("...the balance brought forward from before tracking is not counted as overdue: it is given apart",
      cu["before_tracking_sen"] == S(4000) and cu["before_tracking_count"] == 1, cu)
cu31 = card("customers", EXA, today=date(2026, 11, 25))
check("...at 30 days an invoice turns overdue (IV-1025 is 31 days old on 25 November)", cu31["overdue_sen"] == S(4700) and cu31["overdue_count"] == 2, cu31)
check("...and is out of date when SQL's data is more than 3 days old", cu31["stale"] and not cu["stale"])
# review R43: a company kept here with no books says so, never No balances (read as nothing owed)
check("...a company kept here with no books: 'No books kept here'; nothing fetched: 'Nothing fetched from SQL yet'",
      card("customers", EXH)["empty"] == "No books kept here" and card("suppliers", EXH)["empty"] == "No books kept here"
      and card("customers", EXN)["empty"] == "Nothing fetched from SQL yet")
su = card("suppliers", EXA)
check("Suppliers due: bills overdue (older than 30 days) and due in the next 14 days, brought forward apart",
      (su["overdue_sen"], su["overdue_count"], su["due_sen"], su["due_count"], su["before_tracking_sen"]) == (S(900), 1, S(600), 1, S(3000)), su)

# ---------- HR and requests ----------
check("the HR cards read 'Add your staff to see this', Requests waiting 'Nothing waiting'",
      all(card(k, EXA)["empty"] == "Add your staff to see this" for k in ("leave", "dates", "headcount")) and card("requests", EXA)["empty"] == "Nothing waiting")

# ---------- the routes: one per card, all companies or one, a failing card alone ----------
CARDS = list(ov.CARDS)
check("14 cards (the two charts read as one), each on its own route", len(CARDS) == 14 and all(call("get", f"/api/overview/{k}?month={M}").status_code == 200 for k in CARDS))
allc = j("get", f"/api/overview/checklist?month={M}")
check("...with All companies every company in use, with its kind", [x["code"] for x in allc["companies"]] == ["EXA", "EXH", "EXN"]
      and [x["kind_label"] for x in allc["companies"]] == ["Kept in SQL Account", "Kept here", "Kept in SQL Account"], allc)
one = j("get", f"/api/overview/checklist?month={M}&entity_id={EXH}")
check("...or the one company the switcher chose", [x["code"] for x in one["companies"]] == ["EXH"])
check("an unknown card, a bad month or company is refused", call("get", f"/api/overview/salaries?month={M}").status_code == 404
      and call("get", "/api/overview/bank?month=2026-13").status_code == 400 and call("get", f"/api/overview/bank?month={M}&entity_id=999").status_code == 404)
real = ov.CARDS["bank"]
ov.CARDS["bank"] = lambda *a: 1 / 0
failed = call("get", f"/api/overview/bank?month={M}")
others = [call("get", f"/api/overview/{k}?month={M}").status_code for k in CARDS if k != "bank"]
ov.CARDS["bank"] = real
check("a card that fails answers with its own error, and every other card still answers",
      failed.status_code == 500 and "could not be worked out" in failed.get_json()["error"] and set(others) == {200}, (failed.status_code, others))
ro = j("get", f"/api/overview/rollover?month={M}")
check("the rollover banner's route: the next month and the companies that have it set up", ro["next_month"] == "2026-11" and ro["set_up"] == [EXA, EXN], ro)
act = j("get", "/api/overview/activity")["items"]
act_h = j("get", f"/api/overview/activity?entity_id={EXH}")["items"]
check("Recent activity: the newest changes from the audit trail, newest first, in words with who, company and when",
      len(act) == 6 and all(set(x) == {"id", "at", "who", "source", "company", "text"} and x["text"] for x in act)
      and [x["id"] for x in act] == sorted((x["id"] for x in act), reverse=True), act)
check("...for the company the switcher chose: what was done, by the route it came from",
      [x["text"] for x in act_h][:3] == ["Marked a month as filed, or reopened it", "Added a payment", "Set up a month"] and {x["company"] for x in act_h} == {"EXH"}, act_h)

# ---------- never on the Overview ----------
payloads = [j("get", f"/api/overview/{k}?month={m}{q}") for k in CARDS for m in (M, "2026-11") for q in ("", f"&entity_id={EXA}")]
payloads.append({"activity": j("get", "/api/overview/activity")})
text = json.dumps(payloads)
PAY_WORDS = (str(SALARY), f"{SALARY:,.2f}", str(S(SALARY)), str(NPAY), f"{NPAY:,.2f}", str(S(NPAY)), "Salaries - test", "Test Payee")
bad = [w for w in (ACCT_NO, BANK_DETAILS, REG_NO, ADDRESS, "Example Bank", "Example Alpha Sdn Bhd") + PAY_WORDS if w in text]
check("no card and no activity line holds a pay figure, a bank account number, bank details, a registration number, an address or a name",
      not bad, bad)
keys = set()


def walk(x):
    if isinstance(x, dict):
        for k, v in x.items():
            keys.add(k)
            walk(v)
    elif isinstance(x, list):
        for v in x:
            walk(v)


walk(payloads)
check("...nor any field for one", not keys & {"number", "bank_details", "address", "ic", "passport", "tax_no", "epf_no", "old_reg_no", "name", "description", "salary"},
      keys & {"number", "bank_details", "address", "ic", "passport", "tax_no", "epf_no", "old_reg_no", "name", "description", "salary"})

# Next up on the Overview: a pay-type payment (salary, director's allowance) never with its name or amount
with db.connect() as r:
    days = [date(2026, 11, d) for d in (1, 8, 12, 16, 20, 26)]
    nrows = [x for day in days for x in nextup.items(r, day)] + [x for day in days for x in nextup.items(r, day, EXN)]
    nexts = [nextup.upcoming(r, day) for day in days]
ntext = json.dumps([[x["text"] for x in nrows], nexts])
check("Next up names no one's pay: no salary or allowance description, no pay amount, on any day",
      not [w for w in PAY_WORDS + ("Director fee",) if w in ntext], [w for w in PAY_WORDS + ("Director fee",) if w in ntext])
sal_rows = [x for x in nrows if x["key"].endswith(":pay-2026-11")]
check("...a month's salaries due soon are one row, counted, with no amount: 'Pay salaries for November (1 payment)'",
      sal_rows and all(x["text"] == "Pay salaries for November (1 payment)" and x["amount"] is None and x["rule"] == 5 for x in sal_rows), sal_rows[:2])
part = [x for x in nrows if x["rule"] == 8 and x["entity_id"] == EXN]
check("...a part-paid allowance says so with no amounts", part and all(x["text"] == "A director allowance payment is part paid: not all of it is found on the EXN statements"
                                                                        and x["amount"] is None for x in part), part[:1])
check("...and no row carries a pay amount", not [x for x in nrows if x["amount"] in (SALARY, NPAY, NDIR, round(NDIR - 1000, 2))],
      [x["text"] for x in nrows if x["amount"] in (SALARY, NPAY, NDIR, round(NDIR - 1000, 2))])

# ---------- the page ----------
routes = {"/api/meta": j("get", "/api/meta"), "/api/audit/status?quick=1": {"ok": True}}
with db.connect() as r:
    items = nextup.items(r, TODAY)
    routes["/api/next"] = {"today": TODAY.isoformat(), "items": items, "older_open_months": nextup.older_open(r, TODAY), "next_due": None}
    for scope in (EXA, EXN):  # one company's Overview reads that company's list
        routes[f"/api/next?entity_id={scope}"] = {"today": TODAY.isoformat(), "items": nextup.items(r, TODAY, scope),
                                                  "older_open_months": nextup.older_open(r, TODAY, scope), "next_due": None}
    # EXH has nothing to do: its Overview says so with its own next due (made up here), never another company's
    routes[f"/api/next?entity_id={EXH}"] = {"today": TODAY.isoformat(), "items": [], "older_open_months": [],
                                            "next_due": {"due": "2026-12-01", "text": "Pay Test bill from EXH"}}
    for scope in (None, EXA, EXN, EXH):
        q = f"month={M}" + (f"&entity_id={scope}" if scope else "")
        for k in CARDS:
            if not (k == "pl" and scope is None):  # Profit or loss can't load with All companies: the failing card
                routes[f"/api/overview/{k}?{q}"] = ov.card(r, k, M, scope, TODAY)
        routes[f"/api/overview/rollover?{q}"] = ov.rollover(r, M, scope)
        routes[f"/api/overview/activity?{q}"] = {"items": ov.activity(r, scope)}
    pl_all = ov.card(r, "pl", M, None, TODAY)
with db.connect() as r:  # the page draws the funds card as it is with EXA's salary still to pay: its figure is the same, the salary in none of it
    for scope in (None, EXA, EXN, EXH):
        routes[f"/api/overview/funds?month={M}" + (f"&entity_id={scope}" if scope else "")] = ov.card(r, "funds", M, scope, TODAY)
fx = tmp / "fixture.json"
fx.write_text(json.dumps({"exa": EXA, "exh": EXH, "exn": EXN, "month": M, "routes": routes, "pl_all": pl_all, "cards": CARDS}), encoding="utf-8")

PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, posts = [], asked = [], focused = [], scrolled = [], delay = {};
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, classList: { add() {}, remove() {} },
  setAttribute() {}, getAttribute() { return null; }, focus() { focused.push(id); }, scrollIntoView() { scrolled.push(id); }, remove() { delete els[id]; }, querySelectorAll() { return []; }, querySelector() { return null; },
  addEventListener() {}, contains() { return false; } };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, addEventListener() {}, activeElement: null };
async function fetch(path, init = {}) {
  if (init.method && init.method !== "GET") { posts.push([init.method, path, init.body && typeof init.body === "string" ? JSON.parse(init.body) : null]); return { ok: true, status: 200, json: async () => ({ ok: true, id: 9999 }) }; }
  asked.push(path);
  if (delay[path]) await new Promise(res => setTimeout(res, delay[path]));
  const r = fx.routes[path];
  if (r === undefined) return { ok: false, status: 500, json: async () => ({ error: "not stubbed: " + path }) };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(r)) };
}
// The page's today is 5 November 2026: still October's payroll cycle (the rollover day is the 10th), with November set up for EXA.
class FixedDate extends Date { constructor(...a) { if (a.length) super(...a); else super(2026, 10, 5, 10, 0, 0); } static now() { return new FixedDate().getTime(); } }
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, Date: FixedDate,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: {} });
const run = code => vm.runInContext(code, ctx);
const pause = () => new Promise(r => setTimeout(r, 30));
const out = {};
const ACCT = ["pl", "customers", "bank", "suppliers", "charts"];  // what can be listed under Nothing to show yet
// a card's markup, wherever it is drawn: in its own place, or (an Accounting card) under Nothing to show yet
const under = k => ACCT.includes(k) && !el("ov-g-" + k).hidden ? el("ov-g-" + k).innerHTML : "";
const slots = () => Object.fromEntries(fx.cards.map(k => [k, { html: el("ov-c-" + k).innerHTML + under(k), hidden: !!el("ov-c-" + k).hidden && !under(k),
  grouped: !!under(k), place: el("ov-c-" + k).innerHTML }]));
const column = () => ({ nothing: !el("ov-nothing").hidden, count: el("ov-nothing-n").textContent, stack: !el("ov-stack").hidden, hr: !el("ov-hr").hidden });
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await pause();
  const set = scope => run(`state.view = "overview"; state.entity = ${scope || fx.exa}; state.month = "${fx.month}"; state.day = dayKey(); state.addr = { all: ${!scope}, id: null, params: {} }`);
  const show = async (scope) => { set(scope);
    await run("render()"); await run("OV.done"); const main = el("main").innerHTML;
    return { main, cards: slots(), column: column(), roll: (main.match(/<div id="ovRollBox">([\s\S]*?)<\/div>\s*<div class="ov-bar">/) || [, ""])[1], next: (main.match(/<div id="nextUp">([\s\S]*?)<\/div>\s*<section aria-labelledby="ov-h-attention"/) || [, ""])[1] }; };
  await show(null); asked.length = 0;
  out.all = await show(null);
  out.asked = asked.slice();
  // Try again on the card that failed: only it is read again
  fx.routes[`/api/overview/pl?month=${fx.month}`] = fx.pl_all; asked.length = 0;
  await run(`ovRetry("pl")`); out.retried = { pl: el("ov-c-pl").innerHTML, asked: asked.slice() };
  out.exa = await show(fx.exa);
  out.exn = await show(fx.exn);
  asked.length = 0; out.exh = await show(fx.exh); out.exh_asked = asked.slice();
  // Try again moves the focus only when its answer was drawn on the page it was asked for
  await show(fx.exa); focused.length = 0;
  scrolled.length = 0; await run(`ovRetry("checklist")`); out.focus_same = focused.slice(); out.scroll_same = scrolled.slice();
  focused.length = 0; await run(`ovRetry("attention")`); out.focus_attn = focused.slice();
  const slow = ["checklist", "attention"].map(k => `/api/overview/${k}?month=${fx.month}&entity_id=${fx.exa}`);
  for (const p of slow) delay[p] = 250;
  const late = run(`ovRetry("checklist")`), lateAttn = run(`ovRetry("attention")`);
  await pause(); await show(fx.exn); focused.length = 0;
  await late; await lateAttn; out.focus_late = focused.slice();
  for (const p of slow) delete delay[p];
  // ---- the Accounting cards with nothing to show: grouped once all four have answered, never one loading or failed ----
  const path = (k, scope) => `/api/overview/${k}?month=${fx.month}` + (scope ? `&entity_id=${scope}` : "");
  const kept = JSON.parse(JSON.stringify(fx.routes));
  const reset = () => { fx.routes = JSON.parse(JSON.stringify(kept)); for (const k of Object.keys(delay)) delete delay[k]; };
  // Bank filled, the other three with nothing, one of them slow
  fx.routes[path("bank", fx.exh)] = fx.routes[path("bank", fx.exa)];
  delay[path("suppliers", fx.exh)] = 150;
  set(fx.exh); await run("render()"); await pause();
  out.loading = { cards: slots(), column: column() };
  await run("OV.done"); out.one_filled = { cards: slots(), column: column() };
  // Bank can't load: it stays in its place; Try again then finds nothing, and it joins the others
  reset(); delete fx.routes[path("bank", fx.exh)];
  out.bank_failed = await show(fx.exh);
  fx.routes[path("bank", fx.exh)] = kept[path("bank", fx.exh)]; focused.length = 0; scrolled.length = 0;
  await run(`ovRetry("bank")`); out.bank_back = { cards: slots(), column: column(), focused: focused.slice(), scrolled: scrolled.slice() };
  // ---- HR: hidden unless a card has something to show or failed, decided once all four have answered ----
  reset(); delete fx.routes[path("leave", fx.exa)]; delay[path("dates", fx.exa)] = 150;
  set(fx.exa); await run("render()"); await pause(); out.hr_loading = column().hr;
  await run("OV.done"); out.hr_failed = { shown: column().hr, leave: el("ov-c-leave").innerHTML };
  reset(); focused.length = 0; await run(`ovRetry("leave")`); out.hr_gone = { shown: column().hr, focused: focused.slice() };
  const staff = fx.routes[path("headcount", fx.exa)];
  fx.routes[path("headcount", fx.exa)] = { ...staff, companies: staff.companies.map(c => ({ entity_id: c.entity_id, code: c.code, kind: c.kind, kind_label: c.kind_label, head: "12", note: "in employment today", line: "12" })) };
  await show(fx.exa); out.hr_full = { shown: column().hr, card: el("ov-c-headcount").innerHTML };
  reset();
  // ---- more than 5 companies: 5 rows and Show all, kept open while on the Overview ----
  const seven = { ...fx.routes[path("funds")], companies: [1, 2, 3, 4, 5, 6, 7].map(i => ({ entity_id: 100 + i, code: "C0" + i, kind: "here", kind_label: "Kept here", set_up: true, stored: true, as_at: "2026-11-20", bills_to_pay: i * 10 })) };
  fx.routes[path("funds")] = seven;
  await show(fx.exa); await show(null); out.many_first = el("ov-c-funds").innerHTML;
  focused.length = 0; run(`ovMore("funds")`); out.many_all = { html: el("ov-c-funds").innerHTML, focused: focused.slice() };
  await show(null); out.many_again = el("ov-c-funds").innerHTML;
  run(`render.last = "entity:1"`); await show(null); out.many_back = el("ov-c-funds").innerHTML;
  reset(); await show(null);
  // ---- the "?" closes on a click outside it and on Escape ----
  const fake = open => { const d = { open, summary: { focus() { focused.push("summary"); } }, inside: {}, contains(x) { return x === d.inside; }, querySelector() { return d.summary; } }; return d; };
  const one = fake(true), two = fake(true);
  document.querySelectorAll = s => s === "details.ov-about[open]" ? [one, two].filter(d => d.open) : [];
  ctx.__inside = one.inside; run("ovAboutAway(__inside)"); out.about_away = [one.open, two.open];
  focused.length = 0; document.activeElement = one.inside; out.about_esc = [run("ovAboutEscape()"), one.open, focused.slice(), run("ovAboutEscape()")];
  delete document.querySelectorAll; document.activeElement = null;
  // the totals with All companies, on made-up answers: never an unknown figure as 0, never one currency added into another
  run(`state.view = "overview"; state.month = "${fx.month}"; state.addr = { all: true, id: null, params: {} }`);
  const co = (id, code, more) => ({ entity_id: id, code, kind: "sql", kind_label: "Kept in SQL Account", ...more });
  const calm = (card, cs) => run(`ovCalm(${JSON.stringify(card)}, ${JSON.stringify({ companies: cs })})`);
  const fund = (n, more) => ({ set_up: true, stored: true, as_at: "2026-11-20", bills_to_pay: n, ...more });
  const acct = (cur, bal, inn = 0, outt = 0) => ({ accounts: [{ label: "Main", currency: cur, balance: bal, date: "2026-10-31" }], runs_to: "2026-10-31", stale: false });
  const bank = (totals) => ({ ...acct("MYR", 0), totals });
  const zeroes = { past_due: 0, part_paid: 0, docs_missing: 0, to_explain: 0, not_in_sql: 0, filed: false, filed_at: null, before_tracking: false };
  const pl = (m, y) => ({ month_sen: m, ytd_sen: y, upto: "2026-10-31", sql_to: "2026-11-17", fy_start: "2026-01-01", stale: false });
  out.t = {
    funds_notset: calm("funds", [co(1, "AAA", fund(5000)), co(2, "BBB", { set_up: false, empty: "October 2026 isn't set up yet: set it up on the Monthly checklist to see what is still to pay" })]),
    funds_none: calm("funds", [co(1, "AAA", { set_up: false, empty: "October 2026 isn't set up yet: set it up on the Monthly checklist to see what is still to pay" })]),
    funds_one: calm("funds", [co(1, "AAA", fund(1234.5))]),
    funds_huge: calm("funds", [co(1, "AAA", fund(617348628))]),
    // filed months: always shown with their day
    att_all_filed: run(`ovAttention(${JSON.stringify({ companies: [co(1, "AAA", { ...zeroes, filed: true, filed_at: "2026-10-03T09:00:00" }), co(2, "BBB", { ...zeroes, filed: true, filed_at: "2026-10-05T09:00:00" })] })})`),
    att_one_filed: run(`ovAttention(${JSON.stringify({ companies: [co(1, "AAA", { ...zeroes, filed: true, filed_at: "2026-10-03T09:00:00" }), co(2, "BBB", { ...zeroes })] })})`),
    att_filed_busy: run(`ovAttention(${JSON.stringify({ companies: [co(1, "AAA", { ...zeroes, filed: true, filed_at: "2026-10-03T09:00:00" }), co(2, "BBB", { ...zeroes, past_due: 2 })] })})`),
    att_single_filed: run(`state.addr = { all: false, id: null, params: {} }; state.entity = 1; ovAttention(${JSON.stringify({ companies: [co(1, "AAA", { ...zeroes, filed: true, filed_at: "2026-10-03T09:00:00" })] })})`),
    cl_single_filed_open: calm("checklist", [co(1, "AAA", { done: 4, total: 6, filed_at: "2026-10-03T09:00:00" })]),
    _all_again: run(`state.addr = { all: true, id: null, params: {} }; ""`),
    cl_all_filed: calm("checklist", [co(1, "AAA", { done: 6, total: 6, filed_at: "2026-10-03T09:00:00" }), co(2, "BBB", { done: 4, total: 6, filed_at: "2026-10-05T09:00:00" })]),
    cl_one_filed: calm("checklist", [co(1, "AAA", { done: 6, total: 6, filed_at: "2026-10-03T09:00:00" }), co(2, "BBB", { done: 4, total: 6, filed_at: null })]),
    due_mixed: calm("due", [co(1, "AAA", { overdue: { n: 3, sums: { MYR: 739 }, pay_n: 0 }, soon: { n: 2, sums: { MYR: 1200 }, pay_n: 0 }, days: 7, link_month: "2026-10" }),
                            co(2, "BBB", { overdue: { n: 1, sums: { USD: 100 }, pay_n: 0 }, soon: { n: 1, sums: {}, pay_n: 1 }, days: 7, link_month: "2026-10" })]),
    funds_known: calm("funds", [co(1, "AAA", fund(5000)), co(2, "BBB", fund(2000))]),
    bank_mixed: calm("bank", [co(1, "AAA", bank({ MYR: { balance: 80000, in: 100, out: 50 } })), co(2, "BBB", bank({ USD: { balance: 17480, in: 0, out: 0 } }))]),
    bank_both: calm("bank", [co(1, "AAA", bank({ MYR: { balance: 80000, in: 100, out: 50 }, USD: { balance: 100, in: 0, out: 0 } })),
                              co(2, "BBB", bank({ MYR: { balance: -1250, in: 0, out: 10 }, USD: { balance: 50, in: 0, out: 0 } }))]),
    bank_neg: calm("bank", [co(1, "AAA", bank({ MYR: { balance: -1250, in: 0, out: 1250 } }))]),
    pl_unknown: calm("pl", [co(1, "AAA", pl(150000, 560000)), co(2, "BBB", pl(null, null))]),
    pl_known: calm("pl", [co(1, "AAA", pl(150000, 560000)), co(2, "BBB", pl(-50000, 0))]),
    pl_nototal: calm("pl", [co(1, "AAA", pl(null, null)), co(2, "BBB", pl(null, null))]),
    due_left: calm("due", [co(1, "AAA", { overdue: { n: 3, sums: { MYR: 500 }, pay_n: 1, zakat_n: 1 }, soon: { n: 1, sums: {}, pay_n: 1, zakat_n: 0 }, days: 7 })]),
    due_zakat: calm("due", [co(1, "AAA", { overdue: { n: 1, sums: {}, pay_n: 0, zakat_n: 1 }, soon: { n: 0, sums: {}, pay_n: 0, zakat_n: 0 }, days: 7 })]),
    due_person: calm("due", [co(1, "AAA", { overdue: { n: 2, sums: { MYR: 70 }, pay_n: 0, zakat_n: 0, person_n: 1 }, soon: { n: 1, sums: {}, pay_n: 0, zakat_n: 0, person_n: 1 }, days: 7 })]),
    due_soon: calm("due", [co(1, "AAA", { overdue: { n: 0, sums: {}, pay_n: 0, zakat_n: 0 }, soon: { n: 2, sums: { MYR: 90 }, pay_n: 0, zakat_n: 0 }, days: 7 })]),
    due_none: calm("due", [co(1, "AAA", { overdue: { n: 0, sums: {}, pay_n: 0, zakat_n: 0 }, soon: { n: 0, sums: {}, pay_n: 0, zakat_n: 0 }, days: 7 })]),
    sup_zero: calm("suppliers", [co(1, "AAA", { overdue_sen: 0, overdue_count: 0, due_sen: 0, due_count: 0, before_tracking_sen: 0, count: 2, days: 14, sql_to: "2026-11-17" }), co(2, "BBB", { empty: "No balances", overdue_sen: 0, before_tracking_sen: 0 })]),
    sup_due: calm("suppliers", [co(1, "AAA", { overdue_sen: 0, overdue_count: 0, due_sen: 500000, due_count: 1, before_tracking_sen: 0, count: 1, days: 14 }), co(2, "BBB", { empty: "No balances", overdue_sen: 0, before_tracking_sen: 0 })]),
    cus_zero: calm("customers", [co(1, "AAA", { overdue_sen: 0, overdue_count: 0, before_tracking_sen: 0, count: 2, sql_to: "2026-11-17" })]),
    // the strip's links: by counter, then by company
    att_busy: run(`ovAttention(${JSON.stringify({ companies: [co(1, "AAA", { ...zeroes, docs_missing: 5, not_in_sql: 1 }), co(2, "BBB", { ...zeroes, past_due: 6, docs_missing: 2, not_in_sql: null }),
                                                             co(3, "CCC", { ...zeroes, before_tracking: true, to_explain: 4 })] })})`),
    att_one_busy: run(`state.addr = { all: false, id: null, params: {} }; state.entity = 1; ovAttention(${JSON.stringify({ companies: [co(1, "AAA", { ...zeroes, past_due: 2 })] })})`),
    att_loading: run(`ovLoading("attention")`),
    att_failed: run(`ovFailed("attention", "the records are busy")`),
  };
  // the addresses the links write, read back
  run(`state.addr = { all: true, id: null, params: {} }`);
  out.parse = {};
  for (const page of [out.exa, out.all]) for (const k of Object.keys(page.cards)) for (const m of page.cards[k].html.matchAll(/href="(#[^"]+)"/g)) out.parse[m[1].replace(/&amp;/g, "&")] = JSON.parse(run(`JSON.stringify(parseAddr(${JSON.stringify(m[1].replace(/&amp;/g, "&"))}))`));
  out.mark = run(`JSON.stringify([{ id: 1, paid_date: null, flag: { tone: "bad" } }, { id: 2, paid_date: null, flag: { tone: "warn" } }, { id: 3, paid_date: "2026-10-01", flag: null }].filter(markFor("past_due").pay).map(p => p.id))`);
  // the rollover banner dismissed stays away for this month and company choice
  await show(null); await run(`ovRoll("dismiss")`); out.dismissed = (await show(null)).roll;
  // Add a payment from the Overview asks which company
  await show(null); await run("addPaymentDrawer()");
  out.np_all = { drawer: el("drawer").innerHTML, errs: run("JSON.stringify(npErrors())") };
  run(`npCompany(${fx.exh})`); out.np_pick = { acct: el("ap-acct").innerHTML, eyebrow: el("np-eyebrow").textContent };
  el("ap-desc").value = "Stationery - test"; el("ap-cat").value = run("npDefault('out')"); el("ap-amt").value = "12.50";
  posts.length = 0; await run("npSave()"); out.np_saved = posts.filter(p => p[1] === "/api/payments");
  await run("closeDrawer(true)");
  await show(fx.exa); await run("addPaymentDrawer()"); out.np_one = el("drawer").innerHTML; await run("closeDrawer(true)");
  run(`state.view = "entity"; state.entity = ${fx.exa}`); await run("addPaymentDrawer()"); out.np_reg = el("drawer").innerHTML; await run("closeDrawer(true)");
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
res = subprocess.run([shutil.which("node"), str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True, encoding="utf-8", timeout=120)
o = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
check("the page script ran", o is not None, res.stderr[-1500:])
if o is None:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)

A, X, N, HERE = o["all"], o["exa"], o["exn"], o["exh"]
order = re.findall(r'id="ov-c-(\w+)"', A["main"])
check("the page's order: the Needs attention strip, then Payments (Due and overdue first), Accounting and HR",
      order == ["attention", "due", "checklist", "funds", "unapproved", "pl", "customers", "bank", "suppliers", "charts", "leave", "dates", "headcount", "requests"]
      and re.findall(r'class="ov-rh" tabindex="-1">([^<]+)<', A["main"]) == ["Payments · October 2026", "Accounting · October 2026, balances as at today", "HR · today"], order)
check("...all inside one wrapper, Due and overdue and Profit or loss spanning two places",
      A["main"].startswith('<div class="ov-page">') and 'class="ov-slot ov-wide" id="ov-c-due"' in A["main"] and 'class="ov-slot ov-wide" id="ov-c-pl"' in A["main"]
      and A["main"].count("ov-wide") == 2, A["main"][:400])
top = {"heading": "<h1>October 2026 cycle</h1><span>Thursday 5 November 2026</span>" in A["main"],
       "budget": f'href="#/EXA/{M}/payments/budget">Open budget</a>' in A["main"], "add": 'id="addPayment"' in A["main"], "next": "data-next-go=" in A["next"],
       "title": 'id="ov-next-h" tabindex="-1">Next up</h2><span class="ov-chip">All companies</span>' in A["next"], "older": ("Older months still open:" in A["next"]) == bool(routes["/api/next"]["older_open_months"]),
       "words": "Payroll month" not in A["main"] and "The month's checklist and payments" not in A["main"] and "Pick one company" not in A["main"]}
check("the top part: the month's heading with today's date, Open budget, Add a payment, Next up with Go and whose rows it lists", all(top.values()), top)
check("Recent activity and 'How a payment is completed' are gone from the page, and the page no longer asks for the activity",
      "Recent activity" not in A["main"] and "How a payment is completed" not in A["main"] and "ovAct" not in A["main"] and not [x for x in o["asked"] if "activity" in x], o["asked"])
check("the per-company cards, the tiles and 'Show tasks for' are gone", "Show tasks for" not in A["main"] and 'class="stat"' not in A["main"] and "fully documented" not in A["main"])
check("Paid without approval on file stays hidden", 'id="ov-c-unapproved" hidden></div>' in A["main"] and not A["cards"]["unapproved"]["html"])
cards = A["cards"]
check("a card that can't load says 'Could not load, try again', with Try again...",
      "Could not load, try again" in cards["pl"]["html"] and 'data-ov-retry="pl"' in cards["pl"]["html"] and "The other cards are not affected" in cards["pl"]["html"])
check("...it stays in its own place, never counted as nothing to show", not cards["pl"]["grouped"] and not A["column"]["nothing"], A["column"])
check("...and the other cards still show", all("Could not load" not in cards[k]["html"] and cards[k]["html"] for k in cards if k not in ("pl", "unapproved")))
check("Try again reads that card alone, and draws it", o["retried"]["asked"] == [f"/api/overview/pl?month={M}"]
      and '<span class="ov-over plain">Profit</span><b class="ov-big">RM 1,500</b><span class="ov-lbl ov-gap">EXA · Profit RM 5,600 year to date</span>' in o["retried"]["pl"], o["retried"])
check("each card was read on its own route", sum(1 for x in o["asked"] if x.startswith("/api/overview/") and "rollover" not in x) == 13, o["asked"])
att = cards["attention"]["html"]
check("Needs attention, All companies: a link per counter that is not 0, 'CODE · Past due 4', Not in SQL only for SQL companies, the filed company's note",
      f'id="ov-ctr-past_due-{EXA}" aria-label="Past due, 4, EXA. Opens its list">EXA · Past due <b class="bad">4</b></a>' in att
      and f'id="ov-ctr-not_in_sql-{EXA}"' in att and f'id="ov-ctr-not_in_sql-{EXH}"' not in att and f"ov-ctr-past_due-{EXH}" not in att and ">0</b>" not in att
      and f"EXH · Filed {db.short_day(here['closed_at'][:10])}: nothing in it counts as to do" in att, att[:1500])
due_all = cards["due"]["html"]
check("Due and overdue with All companies: the companies added up, a row per company, 'Today', red",
      '<span class="ov-over">5 overdue</span><b class="ov-big bad">RM 1,845</b>' in due_all and '<span class="ov-lbl">1 due in the next 7 days</span><b class="ov-mid">RM 86</b>' in due_all
      and '<span class="ov-code">EXN</span> <span class="ov-val bad">1 payment overdue</span>' in due_all and '<span class="ov-code">EXA</span>' in due_all and '<span class="ov-code">EXH</span>' in due_all
      and '<span class="ov-chip">Today</span>' in due_all and "ov-alert" in due_all and "Amounts leave out 2 pay payments." in due_all, due_all)
check("...each row a link to that company's payments not paid", f'<a class="ov-corow" id="ov-r-due-{EXH}" href="#/EXH/{M}/payments/register?tab=unpaid">' in due_all, due_all)
check("Customers overdue shows the balances from before tracking apart, labelled 'Before tracking'",
      "RM 2,700" in X["cards"]["customers"]["html"] and '<span class="ov-tag">Before tracking RM 4,000</span>' in X["cards"]["customers"]["html"] and "2 balances over 30 days" in X["cards"]["customers"]["html"],
      X["cards"]["customers"]["html"])
fx_html = X["cards"]["funds"]["html"]
check("Still to pay excluding pay, one company: titled as excluding pay, its figure, the words everything still to pay except pay (never 'bills and statutory payments only': claims and consultant fees count), and where it comes from",
      ">Still to pay, excluding pay</h3>" in fx_html and '<b class="ov-num' in fx_html and "everything still to pay except pay" in fx_html
      and "still to pay, excluding pay, on 20 Nov" in fx_html and "bills and statutory payments only" not in fx_html and "claims, consultant fees" in fx_html and "Funds to request" not in fx_html and "Shortfall" not in fx_html
      and not ({f"{SALARY:,.2f}", f"{SALARY:,.0f}"} & {m for m in re.findall(r"[\d,]+(?:\.\d\d)?", fx_html)}), fx_html)
ptr = re.search(r'The full figure, with pay, is on the <a class="link" id="ov-pointer-funds" href="(#[^"]+)">Budget page</a>\.', fx_html)
own = re.search(r'id="ov-link-funds" href="(#[^"]+)"', fx_html)
check("...a plain line says the full figure with pay is on the Budget page, and links there (to the page the card's own link opens)",
      ptr and own and ptr.group(1) == own.group(1) and "budget" in ptr.group(1), (ptr and ptr.group(1), own and own.group(1)))
check("no figure on the page is one person's pay: no pay amount, with sen or whole, in any card, the strip or Next up",
      not {w for w in (f"{SALARY:,.2f}", f"{SALARY:,.0f}", f"{NPAY:,.2f}", f"{NPAY:,.0f}") for page in (A, X, N, HERE)
           for h in [page["next"], o["retried"]["pl"], *[c["html"] for c in page["cards"].values()]] if w in h})
check("one company's Overview: no company rows, and Next up lists only that company's rows (and those of no company), its chip naming it",
      "ov-corow" not in X["cards"]["due"]["html"] and {k.split(":")[1] for k in re.findall(r'data-next-go="([^"]+)"', X["next"])} <= {str(EXA), "-"}
      and {k.split(":")[1] for k in re.findall(r'data-next-go="([^"]+)"', N["next"])} == {str(EXN)}
      and '<span class="ov-chip"><b>EXA</b> · Kept in SQL Account</span>' in X["next"], [re.findall(r'data-next-go="([^"]+)"', x["next"]) for x in (X, N)])
check("a company with nothing yet: its empty sentences", "No checklist for this month yet" in N["cards"]["checklist"]["html"] and "Tracked from November 2026" in N["cards"]["checklist"]["html"]
      and "Nothing fetched from SQL yet" in N["cards"]["pl"]["html"] and "No statement imported for October 2026" in N["cards"]["bank"]["html"]
      # review R12: its November salary is overdue (Due and overdue shows it), so the strip never says Nothing needs attention
      and "Nothing needs attention" not in N["cards"]["attention"]["html"]
      and f'id="ov-ctr-past_due_other-{EXN}"' in N["cards"]["attention"]["html"] and "Past due in other months" in N["cards"]["attention"]["html"],
      {k: v["html"][-300:] for k, v in N["cards"].items() if k in ("checklist", "pl", "bank", "attention")})
nd = N["cards"]["due"]["html"]
check("Due and overdue with only pay overdue: the count is the large text, never RM 0 or the pay, with what the amounts leave out",
      '<span class="ov-over">1 overdue</span><b class="ov-big bad">1 payment</b>' in nd and "Amounts leave out 1 pay payment." in nd
      and "RM 0" not in nd and str(NPAY) not in nd and f"{NPAY:,.0f}" not in nd and "ov-alert" in nd, nd)
check("the HR cards and Requests waiting: their sentence and no link", all("Add your staff to see this" in X["cards"][k]["html"] and 'href="#' not in X["cards"][k]["html"] for k in ("leave", "dates", "headcount"))
      and "Nothing waiting" in X["cards"]["requests"]["html"] and 'href="#' not in X["cards"]["requests"]["html"])
check("...and with nothing to show, the HR section is not shown (its cards still read)", not A["column"]["hr"] and not X["column"]["hr"]
      and all(f"/api/overview/{k}?month={M}" in o["asked"] for k in ("leave", "dates", "headcount", "requests")), (A["column"], X["column"]))
check("HR: nothing shows while its cards load; a card that failed shows the section", o["hr_loading"] is False and o["hr_failed"]["shown"]
      and "Could not load, try again" in o["hr_failed"]["leave"], (o["hr_loading"], o["hr_failed"]))
check("...Try again finding nothing hides it again, the focus on the Accounting heading", not o["hr_gone"]["shown"] and o["hr_gone"]["focused"] == ["ov-row-accounting"], o["hr_gone"])
check("...and one with something to show for a company shows it", o["hr_full"]["shown"] and '<b class="ov-num">12</b>' in o["hr_full"]["card"], o["hr_full"])

# ---------- Nothing to show yet ----------
G = HERE["cards"]
check("the Accounting cards with nothing to show are listed together, the charts after them: 'Nothing to show yet · 5', the stacked card gone",
      all(G[k]["grouped"] and not G[k]["place"] for k in ("pl", "customers", "bank", "suppliers")) and HERE["column"]["nothing"] and HERE["column"]["count"] == "· 5" and G["charts"]["grouped"]
      and not HERE["column"]["stack"], HERE["column"])
check("...in a fixed order: Profit or loss, Customers, Bank, Suppliers", re.findall(r'id="ov-g-(\w+)"', A["main"]) == ["pl", "customers", "bank", "suppliers", "charts"]
      and "Nothing to show yet <span" in A["main"])
check("...each with its sentence, its '?' and its link", "No books yet" in G["pl"]["html"] and "No books kept here" in G["customers"]["html"]
      and "No statement imported for October 2026" in G["bank"]["html"] and "No books kept here" in G["suppliers"]["html"]
      and all(f'id="ov-link-{k}"' in G[k]["html"] and 'aria-label="Where the figures come from: ' in G[k]["html"] and "<h4 " in G[k]["html"] for k in ("pl", "customers", "bank", "suppliers")),
      {k: G[k]["html"][:300] for k in ("pl", "suppliers")})
check("...filled cards are not grouped", not X["column"]["nothing"] and X["column"]["stack"] and not any(X["cards"][k]["grouped"] for k in ("pl", "customers", "bank", "suppliers")), X["column"])
ld, of = o["loading"], o["one_filled"]
check("while one of the four loads, none is grouped: each is in its place, the slow one a skeleton",
      not ld["column"]["nothing"] and not any(ld["cards"][k]["grouped"] for k in ("pl", "customers", "bank", "suppliers")) and "Loading Suppliers due" in ld["cards"]["suppliers"]["place"]
      and "No books yet" in ld["cards"]["pl"]["place"], ld["column"])
check("...once all four have answered, those with nothing move together, below a filled Bank card",
      [k for k in ("pl", "customers", "bank", "suppliers") if of["cards"][k]["grouped"]] == ["pl", "customers", "suppliers"] and of["column"]["count"] == "· 4"
      and of["column"]["stack"] and "RM 53,650" in of["cards"]["bank"]["place"], of["column"])
bf, bb = o["bank_failed"], o["bank_back"]
check("a card that failed is never counted as nothing to show: it stays in the stacked card with Try again",
      not bf["cards"]["bank"]["grouped"] and "Could not load, try again" in bf["cards"]["bank"]["place"] and 'data-ov-retry="bank"' in bf["cards"]["bank"]["place"]
      and bf["column"]["count"] == "· 4" and bf["column"]["stack"], bf["column"])
check("...Try again that finds nothing moves it under Nothing to show yet, the focus on its link there",
      bb["cards"]["bank"]["grouped"] and bb["column"]["count"] == "· 5" and not bb["column"]["stack"] and bb["focused"] == ["ov-link-bank"], bb)
check("...and brought into view there, as the card left its place; one that stayed scrolls nothing", bb["scrolled"] == ["ov-link-bank"] and o["scroll_same"] == [],
      (bb["scrolled"], o["scroll_same"]))
check("the stacked Bank and Suppliers due card has a heading of its own for a screen reader, so its two are not read as part of Customers overdue",
      re.search(r'id="ov-stack"><h3 class="sr-only">Bank and suppliers</h3><div class="ov-slot" id="ov-c-bank"', A["main"]), A["main"][-1500:])

# ---------- more than 5 companies ----------
check("more than 5 companies: 5 rows and 'Show all 7 companies'", o["many_first"].count('class="ov-corow"') == 5 and 'data-ov-more="funds">Show all 7 companies</button>' in o["many_first"], o["many_first"][-600:])
check("...Show all draws every row, the focus on the first new one", o["many_all"]["html"].count('class="ov-corow"') == 7 and "data-ov-more" not in o["many_all"]["html"]
      and o["many_all"]["focused"] == ["ov-r-funds-106"], o["many_all"]["focused"])
check("...kept open while on the Overview, and short again after another page", o["many_again"].count('class="ov-corow"') == 7 and o["many_back"].count('class="ov-corow"') == 5,
      (o["many_again"].count("ov-corow"), o["many_back"].count("ov-corow")))
check("a card's '?' closes on a click outside it, and on Escape with the focus back on it", o["about_away"] == [True, False] and o["about_esc"] == [True, False, ["summary"], False],
      (o["about_away"], o["about_esc"]))

# the links: each card, company row and counter opens its page or its interim landing
P = o["parse"]


def lands(view, **params):
    return any(v and v["view"] == view and v["entity"] == EXA and all(v["params"].get(k) == w for k, w in params.items()) for v in P.values())


check("Checklist opens the Monthly checklist", lands("checklist") and f"#/EXA/{M}/payments/checklist" in P, list(P))
check("Due and overdue opens the register's Not paid tab (until To pay)", lands("entity", tab="unpaid") and f"#/EXA/{M}/payments/register?tab=unpaid" in P)
check("Funds to request opens the Budget", f"#/EXA/{M}/payments/budget" in P)
check("Bank opens Bank and reconciliation", f"#/EXA/{M}/accounting/bank" in P)
check("Profit or loss opens Books on its profit and loss tab", lands("books", tab="pl"))
check("Customers overdue opens Customers and suppliers on its Customers overdue view, Suppliers due on its Suppliers due view (slice 7)",
      "#/EXA/accounting/parties?filter=overdue" in P and "#/EXA/accounting/parties?tab=suppliers&filter=due" in P
      and lands("parties", filter="overdue") and lands("parties", tab="suppliers", filter="due"), list(P))
check("Needs attention: Past due opens the register's Not paid tab with them marked", f"#/EXA/{M}/payments/register?mark=past_due&tab=unpaid" in P and o["mark"] == "[1]", o["mark"])
check("...Part paid the Needs attention tab, Documents missing the checklist's filter, Lines to explain the bank's, Not in SQL its tab",
      f"#/EXA/{M}/payments/register?mark=part_paid&tab=attention" in P and f"#/EXA/{M}/payments/checklist?tab=missing" in P
      and f"#/EXA/{M}/accounting/bank?filter=to_explain" in P and f"#/EXA/{M}/payments/register?tab=nosql" in P, list(P))
check("every link is an address of the app", all(v is not None for v in P.values()), [k for k, v in P.items() if v is None])

# the rollover banner: names the company with November set up and counts only its October rows
rows_exa_oct = sum(1 for r in items if r["month"] == M and r["entity_id"] == EXA)
check("the rollover banner names the company whose next month is set up, counting only its rows of the month on show",
      "EXA and EXN&#39;s November is set up" in A["roll"] and f"which is still open: {rows_exa_oct} thing" in A["roll"] and rows_exa_oct > 0, (A["roll"], rows_exa_oct))
check("...on that company's Overview: November has started", "November has started" in X["roll"] and f"{rows_exa_oct} thing" in X["roll"], X["roll"])
check("...not for a company without it", N["roll"] == "", N["roll"])
check("...and Dismiss keeps it away", o["dismissed"].strip() == "", o["dismissed"])

# one company's Overview reads that company's Next up from the server: its rows, its next due
check("one company's Overview asks the server for that company's list, and says its own next due, never another company's",
      f"/api/next?entity_id={EXH}" in o["exh_asked"] and "/api/next" not in o["exh_asked"]
      and "Pay Test bill from EXH" in o["exh"]["next"] and "All caught up" in o["exh"]["next"] and "data-next-go" not in o["exh"]["next"], o["exh_asked"])
check("Try again moves the focus to the card once its answer is drawn", o["focus_same"] == ["ov-link-checklist"], o["focus_same"])
check("...on the strip, to its first counter", o["focus_attn"] == [f"ov-ctr-past_due-{EXA}"], o["focus_attn"])
check("...but an answer that came back after the page moved on moves no focus (a card and the strip)", o["focus_late"] == [], o["focus_late"])

# the totals with All companies
t = {k: re.sub(r"\s+", " ", v) for k, v in o["t"].items()}


def head(h):
    m = re.search(r'(?:<span class="ov-over[^"]*">([^<]*)</span>)?<b class="ov-(?:big|num)[^"]*">([^<]*)</b>(?:<span class="ov-(?:lbl|why)[^"]*">([^<]*)</span>)?', h)
    return (" ".join(x for x in m.group(1, 2) if x), m.group(3) or "") if m else (None, None)


def row(code, value, tone=""):
    return f'<span class="ov-code">{code}</span> <span class="ov-val{tone}">{value}</span>'


check("Still to pay excluding pay with All companies: the companies' bills added up, each company's row kept",
      head(t["funds_known"]) == ("RM 7,000", "everything still to pay except pay")
      and row("AAA", "RM 5,000.00") in t["funds_known"] and row("BBB", "RM 2,000.00") in t["funds_known"], head(t["funds_known"]))
check("...a company whose month is not set up is not added as 0: the figure of the one that is, naming it, and the other's row says so",
      head(t["funds_notset"]) == ("RM 5,000", "AAA · everything still to pay except pay") and row("BBB", "Not set up", " quiet") in t["funds_notset"], head(t["funds_notset"]))
check("...one company: the exact figure on its row and head, with the pointer to the Budget page; a month not set up: only its words, no pointer",
      head(t["funds_one"]) == ("RM 1,235", "everything still to pay except pay") and "ov-pointer-funds" in t["funds_one"] and "set up yet: set it up on the Monthly checklist to see what is still to pay" in t["funds_none"]
      and "ov-pointer-funds" not in t["funds_none"] and "The full figure" not in t["funds_none"], (head(t["funds_one"]), t["funds_none"][-300:]))
check("Bank: each currency totalled on its own, never one label over two currencies",
      head(t["bank_mixed"]) == ("RM 80,000", "in RM 100 · out RM 50 · also USD 17,480") and "MYR+USD" not in t["bank_mixed"], head(t["bank_mixed"]))
check("...companies added up per currency (ringgit with ringgit, dollars with dollars)", head(t["bank_both"]) == ("RM 78,750", "in RM 100 · out RM 60 · also USD 150"), head(t["bank_both"]))
check("...an overdrawn balance keeps its minus sign", head(t["bank_neg"])[0] == "-RM 1,250", head(t["bank_neg"]))
check("...the company row shows it the same way (-RM 1,250.00, never RM -1,250.00)",
      row("BBB", "-RM 1,250.00 · USD 50.00") in t["bank_both"] and "RM -" not in t["bank_both"], t["bank_both"][-700:])
plain = {k: re.sub(r"<[^>]+>", "|", v) for k, v in t.items()}
check("every company's month filed, every counter 0: Needs attention still shows each company filed, with its day",
      "Nothing needs attention" in plain["att_all_filed"] and "|AAA · Filed 3 Oct|" in plain["att_all_filed"] and "|BBB · Filed 5 Oct|" in plain["att_all_filed"],
      plain["att_all_filed"][-400:])
check("...one filed and one open: the filed one says its day, and only it is listed",
      "Nothing needs attention" in plain["att_one_filed"] and "|AAA · Filed 3 Oct|" in plain["att_one_filed"] and "BBB" not in plain["att_one_filed"], plain["att_one_filed"][-400:])
check("...and beside a company with something to do, the filed one's note says its day", "|AAA · Filed 3 Oct: nothing in it counts as to do|" in plain["att_filed_busy"], plain["att_filed_busy"])
check("...one company's Overview: the month was filed on its day", "October 2026 was filed on 3 Oct" in plain["att_single_filed"], plain["att_single_filed"][-300:])
links = re.findall(r'id="ov-ctr-(\w+?)-(\d)"', t["att_busy"])
check("the strip's links, only those not 0, ordered by counter and then company, the number in its tone",
      links == [("past_due", "2"), ("docs_missing", "1"), ("docs_missing", "2"), ("to_explain", "3"), ("not_in_sql", "1")]
      and 'BBB · Past due <b class="bad">6</b>' in t["att_busy"] and 'AAA · Documents missing <b class="warn">5</b>' in t["att_busy"]
      and "|CCC · Before tracking: only the lines to explain count|" in plain["att_busy"], (links, plain["att_busy"]))
check("...one company chosen: no code, in the words or the label", 'aria-label="Past due, 2. Opens its list">Past due <b class="bad">2</b></a>' in t["att_one_busy"] and "AAA" not in t["att_one_busy"], t["att_one_busy"])
check("...the strip keeps its name while it loads and when it fails, with Try again",
      all("Needs attention</h2>" in t[k] and 'id="ov-h-attention"' in t[k] for k in ("att_loading", "att_failed", "att_busy"))
      and 'aria-busy="true"' in t["att_loading"] and "Could not load, try again" in t["att_failed"] and 'data-ov-retry="attention"' in t["att_failed"], (t["att_loading"], t["att_failed"]))
check("Checklist, every company filed: each row says Filed <day>",
      row("AAA", "6 of 6 · Filed 3 Oct") in t["cl_all_filed"] and row("BBB", "4 of 6 · Filed 5 Oct") in t["cl_all_filed"], plain["cl_all_filed"][-500:])
check("...one filed and one open: only the filed one says so", row("AAA", "6 of 6 · Filed 3 Oct") in t["cl_one_filed"] and row("BBB", "4 of 6") in t["cl_one_filed"])
check("...one company filed with items still open: the note says both", "2 still to do · October 2026 was filed on 3 Oct" in plain["cl_single_filed_open"], plain["cl_single_filed_open"][-400:])
check("...with a progress bar saying how far it is",
      'role="progressbar" aria-label="Checklist progress" aria-valuemin="0" aria-valuemax="12" aria-valuenow="10" aria-valuetext="10 of 12 items done"' in t["cl_one_filed"], t["cl_one_filed"])
check("the server gives the day a month was filed on the Needs attention card", card("attention", EXH)["filed_at"] == here["closed_at"])
xd = X["cards"]["due"]["html"]
check("Due and overdue, one company: the number overdue with its amount, and the number due soon with its amount",
      '<span class="ov-over">4 overdue</span><b class="ov-big bad">RM 1,845</b>' in xd and '<span class="ov-lbl">1 due in the next 7 days</span><b class="ov-mid">RM 86</b>' in xd, xd[-900:])
check("...with All companies, the amounts added per currency, never one into another",
      '<span class="ov-over">4 overdue</span><b class="ov-big bad">RM 739</b><b class="ov-big bad">USD 100</b>' in t["due_mixed"]
      and '<span class="ov-lbl">3 due in the next 7 days</span><b class="ov-mid">RM 1,200</b>' in t["due_mixed"], t["due_mixed"])
check("...the line under them names what the amounts leave out, only what there is of it",
      "Amounts leave out 2 pay payments and 1 zakat payment." in t["due_left"] and "Amounts leave out 1 zakat payment." in t["due_zakat"] and "pay payment" not in t["due_zakat"]
      and "leave out" not in t["due_soon"], (t["due_left"], t["due_zakat"]))
check("...and a one-person company's EPF, SOCSO or PCB counted apart (owner, 18 December)",
      "Amounts leave out 2 statutory payments of a one-person payroll." in t["due_person"] and "RM 70" in t["due_person"], t["due_person"])
check("...overdue with zakat alone: the count is the large text, never RM 0", '<b class="ov-big bad">1 payment</b>' in t["due_zakat"] and "RM 0" not in t["due_zakat"], t["due_zakat"])
check("...nothing overdue: 'Nothing overdue', with no red; nothing at all: 'Nothing due'",
      "Nothing overdue" in t["due_soon"] and "ov-alert" not in t["due_soon"] and "bad" not in t["due_soon"] and '<b class="ov-mid">RM 90</b>' in t["due_soon"]
      and '<span class="ov-why">Nothing due</span>' in t["due_none"] and "ov-alert" not in t["due_none"] and "ov-big" not in t["due_none"], (t["due_soon"], t["due_none"]))
check("Suppliers with nothing overdue or due reads so (a zero balance or none), Customers with nothing over 30 days too",
      '<span class="ov-why">Nothing overdue or due in 14 days</span>' in t["sup_zero"] and '<span class="ov-why">No balances over 30 days</span>' in t["cus_zero"], (t["sup_zero"], t["cus_zero"]))
check("...a company's row with nothing overdue but bills due in 14 days says what is due, never None; None only with neither",
      row("AAA", "RM 5,000.00 due in 14 days") in t["sup_due"] and row("BBB", "None", " quiet") in t["sup_due"]
      and '<span class="ov-code">AAA</span> <span class="ov-val quiet">None<' in t["sup_zero"], (t["sup_due"], t["sup_zero"]))
quiet = {k: re.sub(r"<[^>]+>", "", re.sub(r"<details.*?</details>", "", X["cards"][k]["html"], flags=re.S)) for k in ("pl", "customers", "suppliers")}
check("Profit or loss, Customers overdue and Suppliers due say the date SQL's data runs to on the card: in one company's note",
      all("SQL data to 17 Nov" in v for v in quiet.values()), quiet)
check("...and on each SQL company's row with All companies (not on a company kept here)",
      all(ln.get("EXA", "").endswith("· to 17 Nov") and "to " not in ln.get("EXH", "x") and "to " not in ln.get("EXN", "x")
          for ln in ({m[0]: re.sub(r"<[^>]+>", "", m[1]) for m in re.findall(r'<span class="ov-code">(\w+)</span> <span class="ov-val[^"]*">(.*?)</span><span class="sr-only">', h)}
                     for h in (o["retried"]["pl"], A["cards"]["customers"]["html"], A["cards"]["suppliers"]["html"]))), A["cards"]["customers"]["html"][-900:])
check("Needs attention is named once (the strip's heading), not by a hidden heading too",
      'aria-labelledby="ov-h-attention"' in A["main"] and A["main"].count("Needs attention</h2>") == 1)
about = A["cards"]["due"]["html"]
check("each card's '?' is named for its card and holds its whole source text, each company's sentence too",
      'aria-label="Where the figures come from: Due and overdue"' in about and "from every month still open." in about and "EXA: 4 overdue" in about and "EXN: 1 overdue" in about, about)
root = Path(__file__).resolve().parents[1]
sprite = set(re.findall(r'id="i-([A-Za-z0-9]+)"', (root / "static" / "icons.svg").read_text(encoding="utf-8")))
used = {g for page in (A, X, N) for h in [page["main"], *[c["html"] for c in page["cards"].values()]] for g in re.findall(r"icons\.svg#i-([\w-]+)", h)}
check("a figure of 100,000,000 or more is drawn a size down, a smaller one is not",
      '<b class="ov-num ov-long">RM 617,348,628</b>' in t["funds_huge"] and "ov-long" not in t["funds_one"] and "ov-long" not in t["due_mixed"], t["funds_huge"])
check("every icon the page draws is in the sprite", used <= sprite and {"ovClock", "ovWarn", "ovHelp", "ovList"} <= used, used - sprite)
css_now = (root / "static" / "app.css").read_text(encoding="utf-8")
block = css_now[css_now.index("/* ---------- The Overview ("):css_now.index("/* ---------- Setup (slice 9a")]
bare = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
selectors = [s.strip() for chunk in re.findall(r"([^{};]+)\{", bare) for s in chunk.split(",") if s.strip() and not s.strip().startswith("@")]
check("every new Overview style is under the page's wrapper (or the audit trail notice), so no other page changes",
      selectors and all(s.startswith((".ov-page", "#trailNotice", ".cp", ".sub", ".ov-first")) for s in selectors), [s for s in selectors if not s.startswith((".ov-page", "#trailNotice"))])
whole = [ln for ln in bare.splitlines() if ln.startswith((".ov-page .ov-big, .ov-page .ov-num, .ov-page .ov-mid {", ".ov-page .ov-val {"))]
check("a large figure and a company's value break at spaces only, never inside a number",
      len(whole) == 2 and all("overflow-wrap: normal" in ln for ln in whole), whole)
check("nothing on the Overview is cut short: its own styles have no ellipsis and no nowrap",
      not [ln for ln in block.splitlines() if ln.startswith(".ov-page") and ("ellipsis" in ln or "nowrap" in ln)])
check("the narrow rules come after the base ones: one column, Next up's rows wrapping",
      block.index("@container ov (max-width: 560px)") > block.index(".ov-page .ov-wide { grid-column: span 2; }")
      and ".ov-page .ov-wide { grid-column: auto; }" in block and ".ov-page .ov-nrow { flex-wrap: wrap;" in block)
check("the 'Budget page' link inside its sentence is underlined, not told apart by colour alone",
      ".ov-page .ov-fine a { text-decoration: underline; }" in block
      and block.index(".ov-page .ov-fine a {") > block.index(".ov-page a { color: var(--ov-accent); text-decoration: none; }"))
check("Next up's heading is never squeezed by the company chip: the chip takes the next line", ".ov-page .ov-next .ov-hd h2 { flex: 1 0 auto; }" in block)
check("Profit or loss: a company whose month can't be worked out is not counted as 0; the total says it leaves it out",
      head(t["pl_unknown"]) == ("Profit RM 1,500", "this month, the companies together · leaves out BBB: the month can&#39;t be worked out"), head(t["pl_unknown"]))
check("...with none that can, there is no total", head(t["pl_nototal"]) == ("No total", "AAA and BBB: the month can&#39;t be worked out"), head(t["pl_nototal"]))
check("...and with both known, the companies together", head(t["pl_known"])[0] == "Profit RM 1,000", head(t["pl_known"]))

# Add a payment from the Overview
na = o["np_all"]
check("Add a payment from the Overview asks which company (none chosen with All companies)",
      'id="ap-co"' in na["drawer"] and '<option value="" disabled selected>Choose a company</option>' in na["drawer"] and json.loads(na["errs"]).get("co") == "Choose a company.", na["errs"])
check("...its bank accounts follow the company chosen", "Current" in o["np_pick"]["acct"] and "Main" not in o["np_pick"]["acct"] and "EXH" in o["np_pick"]["eyebrow"], o["np_pick"])
check("...and the payment is added to that company's month", len(o["np_saved"]) == 1 and o["np_saved"][0][2]["entity_id"] == EXH and o["np_saved"][0][2]["month"] == M, o["np_saved"])
check("...one company's Overview starts on that company; the register asks nothing", f'<option value="{EXA}" selected>' in o["np_one"] and 'id="ap-co"' not in o["np_reg"])

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "overview_cards_test" in readme)

shutil.rmtree(tmp, ignore_errors=True)
print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
