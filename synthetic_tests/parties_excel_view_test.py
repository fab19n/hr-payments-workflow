"""Review R38: the Customers and suppliers Excel exports exactly the view on screen, on made-up records only.

The page's Customers overdue and Suppliers due filters (receivables.view) list only the codes the Overview's card
counts, with a total of those shown; the page heads the brought forward bucket "Before tracking". The Excel ignored
the filter, listed everyone and headed the column "Brought forward". Now the page's Excel link carries the filter and
the day its view is as at, and the file lists the same rows with the same figures and headings, names the filter in its
title line, and leaves the Before tracking column out when nothing is brought forward, as the page does. A made-up
company kept in SQL: a customer with an opening and an old invoice, one with only a recent invoice, one 31-60 days old,
and a supplier with a bill overdue, one due soon and one not due yet. Every company, code, document and amount is
invented.

Run: .venv\\Scripts\\python -m synthetic_tests.parties_excel_view_test
"""
import io
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-parties-excel-view-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from openpyxl import load_workbook  # noqa: E402

from hrp import config, db, ledger  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file
ROOT = Path(__file__).resolve().parent.parent

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QXV", "name": "Quillmoor Export Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-471"}]},
]}), encoding="utf-8")


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    print(f"PASS {name}")


def q(sql, args=()):
    with sqlite3.connect(config.DB_PATH) as r:
        r.row_factory = sqlite3.Row
        return [dict(x) for x in r.execute(sql, args)]


def S(rm):
    return int(round(rm * 100))


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def j(path):
    r = c.get(BASE + path, headers=H)
    assert r.status_code == 200, (path, r.status_code, r.data[:800])
    return r.get_json()


def xlsx(path):
    r = c.get(BASE + path, headers=H)
    assert r.status_code == 200, (path, r.status_code, r.data[:800])
    return load_workbook(io.BytesIO(r.data)).active


def cents(v):
    return None if v is None else int(round(v * 100))


EID = q("SELECT id FROM entities WHERE code = 'QXV'")[0]["id"]
AS_AT = "2026-06-30"
con = db.connect()
con.arm("user", "test: the chart, the parties and SQL's documents")
for a in (("100-0000", "SHARE CAPITAL", "equity", None, "CP"), ("300-0000", "TRADE DEBTORS", "asset", "debtor_control", "CA"),
          ("310-1000", "BANK-EXAMPLE 0001", "asset", "bank", "CA"), ("400-0000", "TRADE CREDITORS", "liability", "creditor_control", "CL"),
          ("500-0000", "SALES", "income", None, "SL"), ("600-0000", "PURCHASES", "expense", None, "CO")):
    con.execute("INSERT INTO gl_accounts (entity_id, code, name, type, special, sql_type) VALUES (?, ?, ?, ?, ?, ?)", (EID, *a))
con.execute("UPDATE entities SET fy_start = 1 WHERE id = ?", (EID,))
for kind, name, code, gl in (("customer", "Example Alder Trading - sample", "300-A0001", "300-0000"), ("customer", "Example Beech Stores - sample", "300-A0002", "300-0000"),
                             ("customer", "Example Cork Retail - sample", "300-A0003", "300-0000"), ("supplier", "Example Pulp Mill - sample", "400-S0001", "400-0000"),
                             ("supplier", "Example Twine Works - sample", "400-S0002", "400-0000")):
    con.execute("INSERT INTO parties (entity_id, kind, name, sql_code, gl_code) VALUES (?, ?, ?, ?, ?)", (EID, kind, name, code, gl))
imp = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'x.xlsx', ?, 0, 0)", (EID, db.now())).lastrowid
tb = ledger.new_batch(con, EID, origin="sql", report="trial_balance", sql_import_id=imp, file_name="tb.xlsx", period_from="2026-01-01", period_to="2026-12-31")
# Alder owed 500.00 at 1 January: brought forward from before tracking.
ledger.put_openings(con, EID, tb, "2026-01-01", "sql_tb", [{"code": "300-A0001", "dr_sen": S(500), "cr_sen": 0},
                                                         {"code": "310-1000", "dr_sen": S(10000), "cr_sen": 0},
                                                         {"code": "100-0000", "dr_sen": 0, "cr_sen": S(10500)}], True)
jb = ledger.new_batch(con, EID, origin="sql", report="journal", sql_import_id=imp, file_name="jot.xlsx", period_from="2026-01-01",
                      period_to="2026-12-31", period_source="printed", sections=[{"label": "Sales Journal", "book": "sales"}])


def doc(no, d, book, lines):
    ledger.put_document(con, EID, jb, {"doc_no": no, "doc_date": d, "book": book, "lines": [
        {"code": x[0], "dr_sen": S(x[1]), "cr_sen": S(x[2])} for x in lines]})


doc("IV-0001", "2026-03-01", "sales", [("300-A0001", 1000, 0), ("500-0000", 0, 1000)])   # Alder: over 90 days
doc("IV-0002", "2026-06-20", "sales", [("300-A0002", 400, 0), ("500-0000", 0, 400)])     # Beech: current
doc("IV-0003", "2026-05-15", "sales", [("300-A0003", 300, 0), ("500-0000", 0, 300)])     # Cork: 31-60 days
doc("PI-0001", "2026-03-01", "purchase", [("600-0000", 700, 0), ("400-S0001", 0, 700)])  # overdue
doc("PI-0002", "2026-06-10", "purchase", [("600-0000", 200, 0), ("400-S0001", 0, 200)])  # due within 14 days
doc("PI-0003", "2026-06-25", "purchase", [("600-0000", 150, 0), ("400-S0002", 0, 150)])  # Twine: not due yet
con.commit()
con.disarm()

Q = f"entity={EID}&to={AS_AT}"
QX = f"entity_id={EID}&to={AS_AT}"


def listed(ws):
    """{code: (closing, ageing...)} of the code rows, the heading row, the total rows."""
    head = [x.value for x in ws[5]]
    codes, totals = {}, []
    for r in ws.iter_rows(min_row=6, values_only=True):
        if r[0] in ("Total", "Total of those shown"):
            totals.append((r[0], [cents(v) for v in r[2:len(head) - 1]]))
        elif r[0] and r[1] is not None and r[1] != "In the trial balance" and not str(r[1]).endswith(("(customers)", "(suppliers)")):
            codes[r[0]] = ([cents(v) for v in r[2:len(head) - 1]], r[len(head) - 1])
    return head, codes, totals


# ---------- 1. Customers overdue ----------
d = j(f"/api/books/parties?{Q}&side=customers&view=overdue")
V = d["view"]
ws = xlsx(f"/api/export/books/customers-and-suppliers.xlsx?{QX}&side=customers&view=overdue&as_at={V['as_at']}")
head, codes, totals = listed(ws)
check("the overdue Excel lists only the customers the page's filter lists, not the one with nothing older than 30 days",
      sorted(codes) == ["300-A0001", "300-A0003"], codes)
check("...its headings are the page's: Before tracking, not Brought forward",
      "Before tracking" in head and "Brought forward" not in head, head)
check("...its title line names the filter", "Customers overdue: older than 30 days" in (ws["A2"].value or ""), ws["A2"].value)
check("...and the line under it gives the card's own figures, as the page's strip does",
      "as the Overview's Customers overdue card counts them: 2 balances, 1,300.00" in (ws["A4"].value or "")
      and "Balances from before tracking (500.00) are shown apart" in ws["A4"].value, ws["A4"].value)
ctl = d["controls"][0]
rows = {r["code"]: r for r in ctl["rows"]}
keys = ("opening_sen", "invoiced_sen", "received_sen", "other_sen", "closing_sen")
ages = ["current", "d31_60", "d61_90", "over_90", "brought_forward"]
check("...each row's figures are the page's", all(codes[k][0] == [rows[k][x] for x in keys] + [rows[k]["ageing"][b] for b in ages]
                                                for k in codes), codes)
shown = [rows["300-A0001"], rows["300-A0003"]]
check("...with the total of those shown, not of every customer",
      totals == [("Total of those shown", [sum(r[k] for r in shown) for k in keys] + [sum(r["ageing"][b] for r in shown) for b in ages])], totals)
check("...each row says what the filter counts for it",
      "Older than 30 days: 1,000.00" in codes["300-A0001"][1] and "Before tracking (never overdue): 500.00" in codes["300-A0001"][1],
      codes["300-A0001"][1])
check("...and the check against the trial balance says it counts every customer",
      any(str(r[0] or "").startswith("The check against the trial balance counts every customer, not only those shown.")
          for r in ws.iter_rows(min_row=6, values_only=True)))

# ---------- 2. Suppliers due ----------
d = j(f"/api/books/parties?{Q}&side=suppliers&view=due")
ws = xlsx(f"/api/export/books/customers-and-suppliers.xlsx?{QX}&side=suppliers&view=due&as_at={d['view']['as_at']}")
head, codes, totals = listed(ws)
check("the due Excel lists only the supplier with a bill overdue or due soon", sorted(codes) == ["400-S0001"], codes)
check("...with nothing brought forward, the Before tracking column is left out as on the page",
      "Before tracking" not in head and "Brought forward" not in head and head[-2] == "Over 90 days", head)
check("...its title names the filter and the line under it the card's figures",
      "Suppliers due: overdue and due in the next 14 days" in ws["A2"].value
      and "overdue 700.00 (1 bill), due in the next 14 days 200.00 (1 bill)" in (ws["A4"].value or ""), (ws["A2"].value, ws["A4"].value))
check("...and the row says what is overdue and what is due", "Overdue: 700.00" in codes["400-S0001"][1]
      and "Due in the next 14 days: 200.00" in codes["400-S0001"][1], codes["400-S0001"][1])

# ---------- 3. no filter: everyone, as before, with the page's heading ----------
ws = xlsx(f"/api/export/books/customers-and-suppliers.xlsx?{QX}&side=customers")
head, codes, totals = listed(ws)
check("with no filter every customer is listed, with the full total and no filter named",
      {"300-A0001", "300-A0002", "300-A0003"} <= set(codes) and [t[0] for t in totals] == ["Total"], (codes, totals))
check("...still headed Before tracking", "Before tracking" in head and "Brought forward" not in head
      and "overdue" not in ws["A2"].value.lower(), (head, ws["A2"].value))
r = c.get(BASE + f"/api/export/books/customers-and-suppliers.xlsx?{QX}&side=suppliers&view=overdue", headers=H)
check("a filter that doesn't fit the side is refused in words", r.status_code == 400
      and "overdue view is of customers" in r.get_json()["error"], r.data[:300])

# ---------- 4. the page's link carries the filter and the day it is as at ----------
src = (ROOT / "static" / "js" / "pages" / "parties.js").read_text(encoding="utf-8")
check("the page's Excel link carries the view and its as-at day",
      "customers-and-suppliers.xlsx?${q}&side=${P.side}${v && d.view ? `&view=${v}&as_at=${d.view.as_at}` : \"\"}" in src)
con.close()
print("All Customers and suppliers Excel view tests passed.")
