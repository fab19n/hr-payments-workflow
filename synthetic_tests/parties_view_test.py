"""Slice 7: Customers and suppliers' Customers overdue and Suppliers due views (receivables.view, the parties route's
view=, pages/parties.js), on made-up records only.

The Overview's Customers overdue and Suppliers due cards open Customers and suppliers filtered, and the list must be
exactly what the card counts (slice 1's rule: a customer's balance is overdue once older than 30 days; a supplier's bill
is taken as due 30 days after its date, and due soon within the card's 14 days). A balance brought forward from before
tracking (an opening SQL printed) is never overdue: it is shown apart. A made-up company kept in SQL has a customer
with an opening and an old invoice, one with only a recent invoice, one with an invoice 31-60 days old, and a supplier
with a bill overdue, one due soon and one not due yet. Every company, code, document and amount is invented.

Run: .venv\\Scripts\\python -m synthetic_tests.parties_view_test
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-parties-view-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db, ledger, overview, receivables as rv  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QCV", "name": "Quillmoor Ledger Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-461"}]},
    {"code": "QCW", "name": "Quillmoor Ageing Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-462"}]},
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


def j(method, path, expect=200, **kw):
    r = getattr(c, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:800])
    return r.get_json()


QCV = q("SELECT id FROM entities WHERE code = 'QCV'")[0]["id"]
AS_AT = "2026-06-30"
con = db.connect()
con.arm("user", "test: the chart, the parties and SQL's documents")
for a in (("100-0000", "SHARE CAPITAL", "equity", None, "CP"), ("300-0000", "TRADE DEBTORS", "asset", "debtor_control", "CA"),
          ("310-1000", "BANK-EXAMPLE 0001", "asset", "bank", "CA"), ("400-0000", "TRADE CREDITORS", "liability", "creditor_control", "CL"),
          ("500-0000", "SALES", "income", None, "SL"), ("600-0000", "PURCHASES", "expense", None, "CO")):
    con.execute("INSERT INTO gl_accounts (entity_id, code, name, type, special, sql_type) VALUES (?, ?, ?, ?, ?, ?)", (QCV, *a))
con.execute("UPDATE entities SET fy_start = 1 WHERE id = ?", (QCV,))
for kind, name, code, gl in (("customer", "Example Acorn Trading - sample", "300-A0001", "300-0000"), ("customer", "Example Birch Stores - sample", "300-A0002", "300-0000"),
                             ("customer", "Example Cedar Retail - sample", "300-A0003", "300-0000"), ("supplier", "Example Paper Mill - sample", "400-S0001", "400-0000")):
    con.execute("INSERT INTO parties (entity_id, kind, name, sql_code, gl_code) VALUES (?, ?, ?, ?, ?)", (QCV, kind, name, code, gl))
imp = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'x.xlsx', ?, 0, 0)", (QCV, db.now())).lastrowid
tb = ledger.new_batch(con, QCV, origin="sql", report="trial_balance", sql_import_id=imp, file_name="tb.xlsx", period_from="2026-01-01", period_to="2026-12-31")
# Acorn owed 500.00 at 1 January: brought forward from before tracking.
ledger.put_openings(con, QCV, tb, "2026-01-01", "sql_tb", [{"code": "300-A0001", "dr_sen": S(500), "cr_sen": 0},
                                                         {"code": "310-1000", "dr_sen": S(10000), "cr_sen": 0},
                                                         {"code": "100-0000", "dr_sen": 0, "cr_sen": S(10500)}], True)
jb = ledger.new_batch(con, QCV, origin="sql", report="journal", sql_import_id=imp, file_name="jot.xlsx", period_from="2026-01-01",
                      period_to="2026-12-31", period_source="printed", sections=[{"label": "Sales Journal", "book": "sales"}])


def doc(no, d, book, lines):
    ledger.put_document(con, QCV, jb, {"doc_no": no, "doc_date": d, "book": book, "lines": [
        {"code": x[0], "dr_sen": S(x[1]), "cr_sen": S(x[2])} for x in lines]})


doc("IV-0001", "2026-03-01", "sales", [("300-A0001", 1000, 0), ("500-0000", 0, 1000)])   # Acorn: over 90 days
doc("IV-0002", "2026-06-20", "sales", [("300-A0002", 400, 0), ("500-0000", 0, 400)])     # Birch: current
doc("IV-0003", "2026-05-15", "sales", [("300-A0003", 300, 0), ("500-0000", 0, 300)])     # Cedar: 31-60 days
doc("PI-0001", "2026-03-01", "purchase", [("600-0000", 700, 0), ("400-S0001", 0, 700)])  # overdue
doc("PI-0002", "2026-06-10", "purchase", [("600-0000", 200, 0), ("400-S0001", 0, 200)])  # due within 14 days (20 days old)
doc("PI-0003", "2026-06-25", "purchase", [("600-0000", 150, 0), ("400-S0001", 0, 150)])  # not due yet (5 days old)
con.commit()
con.disarm()

# ---------- 1. the views, as the cards count ----------
V = rv.view(con, QCV, "customers", AS_AT)
card = rv.customers_overdue(con, QCV, AS_AT)
check("Customers overdue: per code, what is older than 30 days; a brought-forward balance apart, never overdue",
      {k: (x["overdue_sen"], x["before_tracking_sen"]) for k, x in V["codes"].items()}
      == {"300-A0001": (S(1000), S(500)), "300-A0002": (0, 0), "300-A0003": (S(300), 0)}, V["codes"])
check("...the codes add up to the card's own figure, which the view carries", sum(x["overdue_sen"] for x in V["codes"].values()) == card["overdue_sen"] == S(1300)
      and V["card"] == card and card["before_tracking_sen"] == S(500), (V["card"], card))
check("...customers are never due soon", all(x["due_sen"] == 0 for x in V["codes"].values()))
W = rv.view(con, QCV, "suppliers", AS_AT, overview.SUPPLIERS_AHEAD)
sc = rv.suppliers_due(con, QCV, AS_AT, overview.SUPPLIERS_AHEAD)
check("Suppliers due: the bill older than 30 days is overdue, the one due within 14 days is due soon, the newest neither",
      W["codes"]["400-S0001"]["overdue_sen"] == S(700) and W["codes"]["400-S0001"]["due_sen"] == S(200)
      and W["codes"]["400-S0001"]["owed_sen"] == S(1050) and W["within"] == 14, W["codes"])
check("...and they are the Suppliers due card's own figures", W["card"] == sc and (sc["overdue_sen"], sc["overdue_count"], sc["due_sen"], sc["due_count"]) == (S(700), 1, S(200), 1), sc)

# ---------- 2. the route ----------
trail = q("SELECT COUNT(*) AS n FROM audit_row")[0]["n"]
d = j("get", f"/api/books/parties?entity={QCV}&to={AS_AT}&side=customers&view=overdue")
check("the route adds the view at the To date, with the list it filters", d["view"]["side"] == "customers" and d["view"]["as_at"] == AS_AT
      and d["view"]["codes"]["300-A0001"]["overdue_sen"] == S(1000) and d["controls"] and d["has_books"] is True, d.get("view"))
ds = j("get", f"/api/books/parties?entity={QCV}&to={AS_AT}&side=suppliers&view=due")
check("...the suppliers' due view with the card's 14 days", ds["view"]["within"] == 14 and ds["view"]["card"]["due_sen"] == S(200))
check("...no view unless asked", "view" not in j("get", f"/api/books/parties?entity={QCV}&to={AS_AT}&side=customers"))
bad = j("get", f"/api/books/parties?entity={QCV}&side=suppliers&view=overdue", expect=400)
check("...the overdue view is of customers, the due view of suppliers, said in words", "overdue view is of customers" in bad["error"], bad)
check("...and reading writes nothing", q("SELECT COUNT(*) AS n FROM audit_row")[0]["n"] == trail)

# ---------- 2b. a card link carries no To date: the view is as at today, as the card counts ----------
# A company whose journal kept ends 4 days ago, with an invoice of 1,000.00 dated 33 days ago: 29 days old at the
# journal's end (not overdue), 33 days old today, so the Overview's card (as at today) counts it overdue. The period's
# To stays the journal's last day; the view is worked out as at today.
QCW = q("SELECT id FROM entities WHERE code = 'QCW'")[0]["id"]
TODAY = date.today()
E, INV = (TODAY - timedelta(days=4)).isoformat(), (TODAY - timedelta(days=33)).isoformat()
con.arm("user", "test: a company whose journal kept ends before today")
START = (TODAY - timedelta(days=60)).isoformat()
for a in (("100-0000", "SHARE CAPITAL", "equity", None, "CP"), ("300-0000", "TRADE DEBTORS", "asset", "debtor_control", "CA"),
          ("310-1000", "BANK-EXAMPLE 0002", "asset", "bank", "CA"), ("500-0000", "SALES", "income", None, "SL")):
    con.execute("INSERT INTO gl_accounts (entity_id, code, name, type, special, sql_type) VALUES (?, ?, ?, ?, ?, ?)", (QCW, *a))
tw = ledger.new_batch(con, QCW, origin="sql", report="trial_balance", sql_import_id=imp, file_name="tb-w.xlsx", period_from=START, period_to=E)
ledger.put_openings(con, QCW, tw, START, "sql_tb", [{"code": "310-1000", "dr_sen": S(100), "cr_sen": 0},
                                                    {"code": "100-0000", "dr_sen": 0, "cr_sen": S(100)}], True)
con.execute("INSERT INTO parties (entity_id, kind, name, sql_code, gl_code) VALUES (?, 'customer', 'Example Damson Goods - sample', '300-D0001', '300-0000')", (QCW,))
jw = ledger.new_batch(con, QCW, origin="sql", report="journal", sql_import_id=imp, file_name="jot-w.xlsx", period_from=START,
                      period_to=E, period_source="printed", sections=[{"label": "Sales Journal", "book": "sales"}])
ledger.put_document(con, QCW, jw, {"doc_no": "IV-0101", "doc_date": INV, "book": "sales", "lines": [
    {"code": "300-D0001", "dr_sen": S(1000), "cr_sen": 0}, {"code": "500-0000", "dr_sen": 0, "cr_sen": S(1000)}]})
con.commit()
con.disarm()
ent_w = con.execute("SELECT * FROM entities WHERE id = ?", (QCW,)).fetchone()
cw = overview.customers(con, ent_w, TODAY.isoformat()[:7], TODAY)
check("(the Overview's card, as at today, counts the 33-day-old invoice overdue)", cw["overdue_sen"] == S(1000) and cw["overdue_count"] == 1, cw)
dw = j("get", f"/api/books/parties?entity={QCW}&side=customers&view=overdue")
check("a filter view asked for with no To date is worked out as at today, the card's own figure",
      dw["view"]["as_at"] == TODAY.isoformat() and dw["view"]["card"]["overdue_sen"] == cw["overdue_sen"]
      and dw["view"]["card"]["overdue_count"] == cw["overdue_count"] and dw["view"]["codes"]["300-D0001"]["overdue_sen"] == S(1000), dw["view"])
check("...while the period's To stays the journal's last day", dw["to"] == E, dw.get("to"))
dw2 = j("get", f"/api/books/parties?entity={QCW}&to={E}&side=customers&view=overdue")
check("...and a To date given still sets the day the view is as at", dw2["view"]["as_at"] == E and dw2["view"]["card"]["overdue_sen"] == 0, dw2["view"])

# ---------- 3. the page draws exactly what the card counts ----------
bundle = app_bundle(tmp / "app.js")
probe = r"""
const fs = require("fs"), vm = require("vm");
const el = id => ({ id, innerHTML: "", textContent: "", value: "", dataset: {}, hidden: false, classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
  addEventListener() {}, setAttribute() {}, getAttribute() { return null; }, removeAttribute() {}, querySelector() { return null; }, querySelectorAll() { return []; }, focus() {} });
const document = { querySelector: () => el("x"), querySelectorAll: () => [], getElementById: () => null, addEventListener() {} };
const ctx = vm.createContext({ document, fetch: () => new Promise(() => {}), console, setTimeout, clearTimeout, URLSearchParams, FormData: class {},
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} } });
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
const [cust, sup, all, late] = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
ctx.__a = cust; ctx.__b = sup; ctx.__c = all; ctx.__d = late;
vm.runInContext(`state.meta = { entities: [{ id: 1, code: "QCV", name: "Quillmoor Ledger Sdn Bhd", uses_sql: 1, active: 1, accounts: [] }] }; state.entity = 1;`, ctx);
const out = {};
out.over = vm.runInContext(`Object.assign(state.parties, { side: "customers", filter: "overdue" }); partiesHtml(__a)`, ctx);
out.due = vm.runInContext(`Object.assign(state.parties, { side: "suppliers", filter: "due" }); partiesHtml(__b)`, ctx);
out.all = vm.runInContext(`Object.assign(state.parties, { side: "customers", filter: null }); partiesHtml(__c)`, ctx);
out.late = vm.runInContext(`Object.assign(state.parties, { side: "customers", filter: "overdue" }); partiesHtml(__d)`, ctx);
console.log(JSON.stringify(out));
"""
(tmp / "probe.js").write_text(probe, encoding="utf-8")
plain = j("get", f"/api/books/parties?entity={QCV}&to={AS_AT}&side=customers")
(tmp / "answers.json").write_text(json.dumps([d, ds, plain, dw]), encoding="utf-8")
out = subprocess.run(["node", str(tmp / "probe.js"), bundle, str(tmp / "answers.json")], capture_output=True, text=True, encoding="utf-8", timeout=60)
h = json.loads(out.stdout) if out.returncode == 0 else {"over": "", "due": "", "all": "", "late": ""}
check("the page drew the three lists", all(h.values()), out.stderr[:800])
o = h["over"]
check("Customers overdue lists the customers the card counts, not the one with nothing older than 30 days",
      'data-bk-party="300-A0001"' in o and 'data-bk-party="300-A0003"' in o and 'data-bk-party="300-A0002"' not in o, o[:600])
check("...says what it is, as at the day, with the card's total, and offers all customers again",
      "Customers overdue: older than 30 days" in o and "1,300.00" in o and "data-pt-fclear" in o and "Show all customers" in o, o[:900])
check("...shows the balance from before tracking apart, never as overdue",
      "Before tracking (never overdue): 500.00" in o and "Older than 30 days: 1,000.00" in o and "never as overdue" in o, o[:900])
check("...and its total is of the customers shown", "Total of those shown" in o)
u = h["due"]
check("Suppliers due names what is overdue and what is due within 14 days, and that a bill is taken as due after 30 days",
      "Suppliers due: overdue and due in the next 14 days" in u and "Overdue: 700.00" in u and "Due in the next 14 days: 200.00" in u
      and "due 30 days after its date" in u and "Show all suppliers" in u, u[:900])
a = h["all"]
check("with no filter every customer is listed, with no filter strip",
      all(f'data-bk-party="300-A000{i}"' in a for i in (1, 2, 3)) and "data-pt-fclear" not in a and "Customers overdue" not in a, a[:600])
w = h["late"]
check("a card link's page quotes the card's own figure as at today: 1 balance, 1,000.00, and lists that customer",
      "card counts them: 1 balance, 1,000.00." in w and 'data-bk-party="300-D0001"' in w, w[:900])
con.close()
print("All parties view tests passed.")
