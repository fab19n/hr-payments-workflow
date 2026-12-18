"""The Customers overdue and Suppliers due views age their rows at the day their card counts at (review R52), on made-up
records only. Every company, code, document and amount is invented.

A made-up company kept in SQL whose trial balance kept starts 60 days ago (the period asked for starts there) and whose
journal ends 4 days ago has an invoice of 1,000.00 dated 33 days ago: 29 days old at
the journal's end, 33 days old today. The Overview's Customers overdue card counts it overdue (as at today). Before, the
view (opened from the card, so with no To date) listed it, but its row was aged at the journal's last day and read
Current, beside "Older than 30 days: 1,000.00". Now:
  - the view's rows are aged at the day the view counts at (today, or the To date given): 31-60 days, nothing current;
  - the plain list (no view) is still aged at the To date, the journal's last day;
  - the reply says the day the rows are aged at (aged_at), and the page's note names it;
  - the Excel file of the view is aged at the same day, and its title line says so.

Run: .venv\\Scripts\\python -m synthetic_tests.parties_view_ageing_test
"""
import io
import json
import os
import sqlite3
import tempfile
from datetime import date, timedelta
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-parties-ageing-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8779}), encoding="utf-8")  # never the live app's port

from openpyxl import load_workbook  # noqa: E402

from hrp import config, db, ledger, overview  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_source  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QAG", "name": "Quillmoor Agewell Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-571"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:1200])


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


def S(rm):
    return int(round(rm * 100))


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def j(path, expect=200):
    r = c.get(BASE + path, headers=H)
    assert r.status_code == expect, (path, r.status_code, r.data[:800])
    return r.get_json()


EID = q("SELECT id FROM entities WHERE code = 'QAG'")[0]["id"]
TODAY = date.today()
END, INV, START = ((TODAY - timedelta(days=n)).isoformat() for n in (4, 33, 60))
con = db.connect()
con.arm("user", "test: a company whose journal kept ends before today")
for a in (("100-0000", "SHARE CAPITAL", "equity", None, "CP"), ("300-0000", "TRADE DEBTORS", "asset", "debtor_control", "CA"),
          ("310-1000", "BANK-EXAMPLE 0003", "asset", "bank", "CA"), ("400-0000", "TRADE CREDITORS", "liability", "creditor_control", "CL"),
          ("500-0000", "SALES", "income", None, "SL"), ("600-0000", "PURCHASES", "expense", None, "CO")):
    con.execute("INSERT INTO gl_accounts (entity_id, code, name, type, special, sql_type) VALUES (?, ?, ?, ?, ?, ?)", (EID, *a))
for kind, name, code, gl in (("customer", "Example Elm Goods - sample", "300-E0001", "300-0000"),
                             ("supplier", "Example Fern Supplies - sample", "400-F0001", "400-0000")):
    con.execute("INSERT INTO parties (entity_id, kind, name, sql_code, gl_code) VALUES (?, ?, ?, ?, ?)", (EID, kind, name, code, gl))
imp = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'x.xlsx', ?, 0, 0)", (EID, db.now())).lastrowid
tb = ledger.new_batch(con, EID, origin="sql", report="trial_balance", sql_import_id=imp, file_name="tb.xlsx", period_from=START, period_to=END)
ledger.put_openings(con, EID, tb, START, "sql_tb", [{"code": "310-1000", "dr_sen": S(100), "cr_sen": 0},
                                                    {"code": "100-0000", "dr_sen": 0, "cr_sen": S(100)}], True)
jb = ledger.new_batch(con, EID, origin="sql", report="journal", sql_import_id=imp, file_name="jot.xlsx", period_from=START,
                      period_to=END, period_source="printed", sections=[{"label": "Sales Journal", "book": "sales"}])
ledger.put_document(con, EID, jb, {"doc_no": "IV-0201", "doc_date": INV, "book": "sales", "lines": [
    {"code": "300-E0001", "dr_sen": S(1000), "cr_sen": 0}, {"code": "500-0000", "dr_sen": 0, "cr_sen": S(1000)}]})
ledger.put_document(con, EID, jb, {"doc_no": "PI-0201", "doc_date": INV, "book": "purchase", "lines": [
    {"code": "600-0000", "dr_sen": S(250), "cr_sen": 0}, {"code": "400-F0001", "dr_sen": 0, "cr_sen": S(250)}]})
con.commit()
con.disarm()
ent = con.execute("SELECT * FROM entities WHERE id = ?", (EID,)).fetchone()
card = overview.customers(con, ent, TODAY.isoformat()[:7], TODAY)
check("(the Overview's card, as at today, counts the 33-day-old invoice overdue)", card["overdue_sen"] == S(1000), card)


def row(d, code):
    return next((r for ctl in d["controls"] for r in ctl["rows"] if r["code"] == code), None)


# ---------- the view, opened from the card (no To date): aged at today ----------
d = j(f"/api/books/parties?entity={EID}&from={START}&side=customers&view=overdue")
r = row(d, "300-E0001") or {}
check("(the period's To stays the journal's last day; the view is as at today)", d["to"] == END and d["view"]["as_at"] == TODAY.isoformat(), (d["to"], d["view"]["as_at"]))
check("the view's row is aged at the day the card counts at: 31-60 days, nothing current",
      (r.get("ageing") or {}).get("d31_60") == S(1000) and (r.get("ageing") or {}).get("current") == 0, r.get("ageing"))
check("...so it agrees with what the view counts overdue for it", d["view"]["codes"]["300-E0001"]["overdue_sen"] == S(1000), d["view"]["codes"])
check("...and the reply says the day the rows are aged at", d.get("aged_at") == TODAY.isoformat(), d.get("aged_at"))
tot = d["controls"][0]["totals"]["ageing"]
check("...the control account's ageing totals follow the rows", tot["d31_60"] == S(1000) and tot["current"] == 0, tot)
ds = j(f"/api/books/parties?entity={EID}&from={START}&side=suppliers&view=due")
rs = row(ds, "400-F0001") or {}
check("the Suppliers due view is aged at its card's day too", ds.get("aged_at") == TODAY.isoformat()
      and (rs.get("ageing") or {}).get("d31_60") == S(250) and ds["view"]["codes"]["400-F0001"]["overdue_sen"] == S(250), (rs.get("ageing"), ds["view"]["codes"]))

# ---------- a To date given: the view and its rows at that day ----------
d2 = j(f"/api/books/parties?entity={EID}&from={START}&to={END}&side=customers&view=overdue")
r2 = row(d2, "300-E0001") or {}
check("with a To date given, the view and its rows are both at that day (29 days old: current, none overdue)",
      d2.get("aged_at") == END and d2["view"]["as_at"] == END and (r2.get("ageing") or {}).get("current") == S(1000)
      and d2["view"]["card"]["overdue_sen"] == 0, (d2.get("aged_at"), r2.get("ageing")))

# ---------- the plain list: aged at the To date, as before ----------
p = j(f"/api/books/parties?entity={EID}&from={START}&side=customers")
rp = row(p, "300-E0001") or {}
check("the plain list (no view) is still aged at the To date, the journal's last day",
      p.get("aged_at") == END and (rp.get("ageing") or {}).get("current") == S(1000), (p.get("aged_at"), rp.get("ageing")))

# ---------- the Excel file of the view ----------
x = c.get(BASE + f"/api/export/books/customers-and-suppliers.xlsx?entity_id={EID}&from={START}&side=customers&view=overdue&as_at={TODAY.isoformat()}", headers=H)
check("(the view's Excel file is made)", x.status_code == 200, x.data[:300])
ws = load_workbook(io.BytesIO(x.data)).active
cells = [[v for v in rr] for rr in ws.iter_rows(values_only=True)]
dmy = TODAY.strftime("%d/%m/%Y")
check("the Excel file's title line says the ageing is at the view's day",
      any(isinstance(v, str) and f"(ageing at {dmy})" in v for rr in cells for v in rr), [rr[0] for rr in cells[:6]])
head = next((rr for rr in cells if rr and rr[0] == "Code"), None)
line = next((rr for rr in cells if rr and rr[0] == "300-E0001"), None)
if head and line:
    got = dict(zip(head, line))
    check("...and the row is aged at it: 31-60 days, nothing current", got.get("31-60 days") == 1000 and not got.get("Current"), got)
else:
    check("...and the row is aged at it: 31-60 days, nothing current", False, cells[:12])

# ---------- the page's note ----------
src = app_source()
check("the page says the ageing is at the day the rows are aged at", "The ageing is at ${esc(fmtDate(d.aged_at || d.to))}" in src)

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "parties_view_ageing_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
