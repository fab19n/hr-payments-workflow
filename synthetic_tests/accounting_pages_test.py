r"""Slice 7: the Accounting report pages, Books (Books.dc.html, BooksLedger.dc.html, BooksStatements.dc.html), Customers
and suppliers (BooksParties.dc.html) and Statutory payables (BooksStatutory.dc.html), on made-up records only.

The server part runs the app on a temporary records folder (Flask's test client): a company kept in SQL with an opening,
sales, receipts, a supplier's bill, a payroll journal crediting the net salaries payable, EPF paid by a voucher linked to
a tracker payment, and its statutory accounts confirmed (EPF and Net salaries payable); a company kept in SQL with a
journal and no opening (its trial balance can't be totalled) and a chart suggesting net salaries and zakat payables, none
confirmed; one with nothing fetched (an empty trial balance); and one kept here with nothing posted (No books yet).

The page part runs the page script in Node against a small stand-in for the page (an element per id), with the server's
answers, and checks: Books' frame, four tabs, the trial balance with its pill (Balances; grey Can't be totalled; none when
empty), an account opening its ledger, a document's lines opened under its row and closed again, the profit and loss and
balance sheet tabs, the Excel link and its failure said in place, a refusal said in place and a server error with its own
reason, one date style, and No books yet; Customers and suppliers: both sides, a statement opened and closed, and No
balances for the company kept here; Statutory payables: a card per authority in the board's order, Net salaries payable
with Net pay and Not paid in full, Not set up cards with Go to Setup, months before tracking folded, Open the payment,
Use this account (one suggestion, as the server is asked), and each table's labels for the narrow-screen layout.

Run: .venv\Scripts\python -m synthetic_tests.accounting_pages_test
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-accounting-pages-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db, ledger, masters  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QAB", "name": "Quillmoor Books Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-471"}]},
    {"code": "QAN", "name": "Quillmoor New Chart Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-472"}]},
    {"code": "QAE", "name": "Quillmoor Empty Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-473"}]},
    {"code": "QAK", "name": "Quillmoor Kept Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-474"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail:
            print("     " + str(detail)[:900])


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
    assert r.status_code == expect, (method, path, r.status_code, r.data[:500])
    return r.get_json()


meta = j("get", "/api/meta")
ids = {e["code"]: e["id"] for e in meta["entities"]}
QAB, QAN, QAE, QAK = ids["QAB"], ids["QAN"], ids["QAE"], ids["QAK"]
CHART = [("100-0000", "SHARE CAPITAL", "equity", None, "CP"), ("150-0000", "RETAINED EARNING", "equity", None, "RE"),
         ("300-0000", "TRADE DEBTORS", "asset", "debtor_control", "CA"), ("310-1000", "BANK-EXAMPLE 0001", "asset", "bank", "CA"),
         ("400-0000", "TRADE CREDITORS", "liability", "creditor_control", "CL"), ("420-1001", "EPF - PAYABLE", "liability", None, "CL"),
         ("420-1006", "ZAKAT PAYABLE", "liability", None, "CL"), ("420-2001", "SALARY PAYABLE", "liability", None, "CL"),
         ("500-0000", "SALES", "income", None, "SL"), ("600-0000", "PURCHASES", "expense", None, "CO"),
         ("900-E001", "EPF - EMPLOYER", "expense", None, "EP"), ("9S0-T002", "SALARY - EXAMPLE", "expense", None, "EP"),
         ("9A0-0001", "AUDIT FEE - EXAMPLE", "expense", None, "EP")]
con = db.connect()
con.arm("user", "test: the made-up books")
for e in (QAB, QAN, QAE, QAK):
    for a in CHART:
        con.execute("INSERT INTO gl_accounts (entity_id, code, name, type, special, sql_type) VALUES (?, ?, ?, ?, ?, ?)", (e, *a))
con.execute("UPDATE entities SET fy_start = 1, first_month = '2026-04' WHERE id = ?", (QAB,))
for kind, name, code, gl in (("customer", "Example Alder Trading - sample", "300-A0001", "300-0000"), ("supplier", "Example Ink Works - sample", "400-S0001", "400-0000")):
    con.execute("INSERT INTO parties (entity_id, kind, name, sql_code, gl_code) VALUES (?, ?, ?, ?, ?)", (QAB, kind, name, code, gl))
imp = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'x.xlsx', ?, 0, 0)", (QAB, db.now())).lastrowid
tb = ledger.new_batch(con, QAB, origin="sql", report="trial_balance", sql_import_id=imp, file_name="tb.xlsx", period_from="2026-01-01", period_to="2026-12-31")
ledger.put_openings(con, QAB, tb, "2026-01-01", "sql_tb", [{"code": "310-1000", "dr_sen": S(50000), "cr_sen": 0},
                                                         {"code": "100-0000", "dr_sen": 0, "cr_sen": S(50000)}], True)
jb = ledger.new_batch(con, QAB, origin="sql", report="journal", sql_import_id=imp, file_name="jot.xlsx", period_from="2026-01-01",
                      period_to="2026-06-30", period_source="printed", sections=[{"label": "Sales Journal", "book": "sales"}])


def doc(eid, batch, no, d, book, lines):
    ledger.put_document(con, eid, batch, {"doc_no": no, "doc_date": d, "book": book, "lines": [
        {"code": x[0], "dr_sen": S(x[1]), "cr_sen": S(x[2]), "description": "made up"} for x in lines]})


doc(QAB, jb, "IV-0001", "2026-02-10", "sales", [("300-A0001", 1200, 0), ("500-0000", 0, 1200)])
doc(QAB, jb, "OR-0001", "2026-03-05", "bank", [("310-1000", 700, 0), ("300-A0001", 0, 700)])
doc(QAB, jb, "PI-0001", "2026-03-01", "purchase", [("600-0000", 300, 0), ("400-S0001", 0, 300)])
for m in ("2026-01", "2026-02", "2026-03", "2026-04", "2026-05"):
    t, n = m[2:4] + m[5:7], db.shift_month(m, 1)
    doc(QAB, jb, f"JV{t}-001", f"{m}-25", "general", [("9S0-T002", 3500, 0), ("420-2001", 0, 3000), ("420-1001", 0, 500)])
    doc(QAB, jb, f"PV{t}-010", f"{n}-10", "bank", [("420-1001", 500, 0), ("900-E001", 550, 0), ("310-1000", 0, 1050)])
    paid = 2500 if m == "2026-04" else 3000  # April's net pay paid short
    doc(QAB, jb, f"PN{t}-005", f"{n}-05", "bank", [("420-2001", paid, 0), ("310-1000", 0, paid)])
# an audit fee accrued to the same account: not a payroll journal, so not net pay (listed apart as another entry)
doc(QAB, jb, "JV2605-009", "2026-05-31", "general", [("9A0-0001", 800, 0), ("420-2001", 0, 800)])
acct = q("SELECT id FROM accounts WHERE entity_id = ?", (QAB,))[0]["id"]
pid = con.execute("""INSERT INTO payments (entity_id, month, account_id, category, description, amount, due_date, paid_date, created_at)
                     VALUES (?, '2026-05', ?, 'statutory', 'EPF May - sample', 1050, '2026-06-15', '2026-06-10', ?)""", (QAB, acct, db.now())).lastrowid
con.execute("""INSERT INTO sql_entries (import_id, entity_id, doc_no, doc_date, amount, payment_id, status, kind)
               VALUES (?, ?, 'PV2605-010', '2026-06-10', 1050, ?, 'linked', 'payment')""", (imp, QAB, pid))
con.execute("INSERT INTO statutory_accounts (entity_id, kind, label, payable_code, employer_code, due_day, sort) VALUES (?, 'epf', 'EPF (KWSP)', '420-1001', '900-E001', 15, 1)", (QAB,))
con.execute("INSERT INTO statutory_accounts (entity_id, kind, label, payable_code, due_day, sort) VALUES (?, 'net', 'Net salaries payable', '420-2001', 7, 2)", (QAB,))
# QAN: a journal and no opening kept, so its trial balance can't be totalled
imp2 = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'y.xlsx', ?, 0, 0)", (QAN, db.now())).lastrowid
jb2 = ledger.new_batch(con, QAN, origin="sql", report="journal", sql_import_id=imp2, file_name="jot2.xlsx", period_from="2026-01-01",
                       period_to="2026-06-30", period_source="printed", sections=[{"label": "Sales Journal", "book": "sales"}])
doc(QAN, jb2, "IV-9001", "2026-02-01", "sales", [("300-0000", 100, 0), ("500-0000", 0, 100)])
con.commit()
con.disarm()
con.close()

# ---------- the server's answers the page reads ----------
F, T = "2026-01-01", "2026-06-30"
NORM = lambda p: re.sub(r"&(from|to|as_at)=[^&]*", "", p)
routes = {}


def take(path, expect=200):
    """The server's answer to path, kept for the page under the path without its dates (the page asks again with the dates
    the first answer gave)."""
    r = c.get(BASE + path, headers=H)
    assert r.status_code == expect, (path, r.status_code, r.data[:300])
    body = r.get_json()
    routes[NORM(path)] = body if r.status_code == 200 else {"__status": r.status_code, **body}
    return body


tb_ab = take(f"/api/books/trial-balance?entity={QAB}&from={F}&to={T}&rollup=1")
check("(the server) QAB's trial balance balances", tb_ab["state"] == "balanced" and tb_ab["has_books"] is True, tb_ab["state"])
tb_an = take(f"/api/books/trial-balance?entity={QAN}&from={F}&to={T}&rollup=1")
check("(the server) QAN's, with no opening kept, can't be totalled", tb_an["state"] == "unknown", tb_an["state"])
tb_ae = take(f"/api/books/trial-balance?entity={QAE}&from={F}&to={T}&rollup=1")
check("(the server) QAE's, its chart entered and nothing fetched, is empty: its accounts listed, nothing to total",
      tb_ae["state"] == "empty" and tb_ae["accounts"] and all(r["opening_sen"] is None for r in tb_ae["accounts"]), tb_ae["state"])
tb_ak = take(f"/api/books/trial-balance?entity={QAK}&from={F}&to={T}&rollup=1")
check("(the server) QAK, kept here with nothing posted, has no books, and its chart alone is an empty trial balance (nothing to total)",
      tb_ak["has_books"] is False and tb_ak["state"] == "empty", tb_ak["state"])
routes["/api/meta"] = meta
take(f"/api/books/ledger?entity={QAB}&from={F}&to={T}&account=310-1000")
take(f"/api/books/profit-and-loss?entity={QAB}&from={F}&to={T}&columns=total")
take(f"/api/books/balance-sheet?entity={QAB}&as_at={T}")
take(f"/api/ledger/doc?entity={QAB}&doc_no=OR-0001")
take(f"/api/ledger/doc?entity={QAB}&doc_no=IV-0001")
take(f"/api/ledger/doc?entity={QAB}&doc_no=JV2604-001")
take(f"/api/books/parties?entity={QAB}&from={F}&to={T}&side=customers")
take(f"/api/books/parties?entity={QAB}&from={F}&to={T}&side=suppliers")
take(f"/api/books/party?entity={QAB}&from={F}&to={T}&code=300-A0001")
take(f"/api/books/parties?entity={QAK}&from={F}&to={T}&side=customers")
st_ab = take(f"/api/statutory?entity={QAB}&from=2026-01&to=2026-05")
before = take(f"/api/statutory?entity={QAN}")
check("(the server) QAN's chart suggests net salaries and zakat, nothing confirmed", not before["configured"]
      and [x["kind"] for x in before["suggestion"]] == ["net", "epf", "zakat"], [x["kind"] for x in before["suggestion"]])
j("post", "/api/statutory/use-suggested", json={"entity_id": QAN, "kind": "net", "payable_code": "420-2001"})
after = j("get", f"/api/statutory?entity={QAN}")
routes[f"/api/statutory?entity={QAN}"] = [before, after]  # read before Use this account, then after
# a refusal and a server error, in place
routes[f"/api/books/balance-sheet?entity={QAN}"] = {"__status": 400, "error": "From is after To: pick a From on or before the To date."}
routes[f"/api/books/profit-and-loss?entity={QAN}&columns=total"] = {"__status": 500, "error": "The server could not read the records (made-up)."}
types = masters.types()

fixture = {"ids": ids, "routes": routes, "pay": pid}
fx = tmp / "fixture.json"
fx.write_text(json.dumps(fixture), encoding="utf-8")

PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, docListeners = {}, fetched = [], posted = [];
let focused = null;
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: false, textContent: "", dataset: {}, listeners: {},
  classList: { add() {}, remove() {}, contains() { return false; }, toggle() {} }, addEventListener(t, f) { (this.listeners[t] ||= []).push(f); },
  querySelectorAll() { return []; }, querySelector() { return null; }, setAttribute(k, v) { this["@" + k] = v; }, getAttribute(k) { return this["@" + k] ?? null; },
  removeAttribute(k) { delete this["@" + k]; }, focus() { focused = id; }, remove() {}, scrollIntoView() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], getElementById: id => els[id] || null,
  addEventListener(t, f) { (docListeners[t] ||= []).push(f); }, createElement: () => el("made-" + Math.random()) };
const norm = p => p.replace(/&(from|to|as_at)=[^&]*/g, "");
const xl = { fail: true };
async function fetch(path, init = {}) {
  fetched.push(path);
  if (init.method && init.method !== "GET") { posted.push({ path, body: JSON.parse(init.body || "{}") }); return { ok: true, status: 200, json: async () => ({ added: 1, ids: [1] }) }; }
  if (path.startsWith("/api/export/")) return xl.fail ? { ok: false, status: 500, text: async () => "<!doctype html><title>500</title>" } : { ok: true, status: 200, headers: { get: () => "" }, blob: async () => ({ size: 1 }) };
  let r = fx.routes[norm(path)];
  if (Array.isArray(r)) r = r.length > 1 ? r.shift() : r[0];
  if (r === undefined && path.startsWith("/api/audit/status")) r = { ok: true };
  if (r === undefined) return { ok: false, status: 404, json: async () => ({ error: "Not stubbed: " + path }) };
  if (r.__status) return { ok: false, status: r.__status, json: async () => JSON.parse(JSON.stringify(r)) };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(r)) };
}
const ctx = vm.createContext({ document, fetch, FormData: class { append() {} }, console, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} }, URL: { createObjectURL: () => "blob:x", revokeObjectURL() {} } });
const run = code => vm.runInContext(code, ctx);
const pause = () => new Promise(r => setTimeout(r, 30));
const target = (dataset = {}, id = "", more = {}) => ({ id, dataset, disabled: false, textContent: "", closest() { return this; }, getAttribute(k) { return this["@" + k] ?? null; }, setAttribute(k, v) { this["@" + k] = v; },
  removeAttribute(k) { delete this["@" + k]; }, classList: { toggle() {}, add() {}, remove() {}, contains() { return false; } }, querySelector() { return null; }, querySelectorAll() { return []; }, ...more });
const fire = async (type, ev) => { for (const f of docListeners[type] || []) await f({ preventDefault() {}, stopPropagation() {}, ...ev }); await pause(); await pause(); };
const click = (dataset, id, more) => fire("click", { target: target(dataset, id, more) });
const out = {};
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await pause();
  const show = async (view, entity) => {
    run(`state.view = ${JSON.stringify(view)}; state.entity = ${entity}; render.company = ${entity}; state.month = "2026-06"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} };`);
    await run("render()"); await pause(); await pause(); return el("main").innerHTML; };
  const body = () => el("booksBody").innerHTML;
  const I = fx.ids;
  // ---- Books ----
  out.bFrame = await show("books", I.QAB); out.bTb = body(); out.bRows = el("bkRows").innerHTML;
  out.bExcel = el("bk-excel").getAttribute("href"); out.bExcelHidden = el("bk-excel").hidden;
  out.bFrom = el("bk-from").value; out.bTo = el("bk-to").value;
  await click({ bkExcel: "1" }, "bk-excel", { getAttribute: k => k === "href" ? out.bExcel : null }); out.bXl = el("bk-xl").innerHTML; out.bAfterXl = body();
  await click({ bkXlClose: "1" }); out.bXlShut = el("bk-xl").innerHTML; out.bXlFocus = focused;
  await click({ bkAcct: "310-1000" }); out.bLedger = body(); out.bLedgerTab = run("state.books.tab + ' ' + state.books.account");
  await click({ bkDoc: "OR-0001", bkKey: "310-1000|OR-0001" }); out.bDocOpen = body(); out.bDocSay = el("bk-say").textContent;
  await click({ bkDoc: "OR-0001", bkKey: "310-1000|OR-0001" }); out.bDocShut = body();
  await click({ bkTab: "pl" }); out.bPl = body();
  await click({ bkTab: "bs" }); out.bBs = body();
  run(`state.books.tab = "tb"`);
  await show("books", I.QAN); out.bUnknown = body();
  run(`state.books.tab = "bs"`); await show("books", I.QAN); out.bRefused = body();
  run(`state.books.tab = "pl"`); await show("books", I.QAN); out.bError = body();
  run(`state.books.tab = "tb"`); await show("books", I.QAE); out.bEmpty = body() + el("bkRows").innerHTML;
  out.bKept = await show("books", I.QAK); out.bKeptBody = body(); out.bKeptExcel = el("bk-excel").hidden;
  out.dates = run(`bkDates("Kept from 01/10/2026-31/10/2026, read 05/11/2026.")`);
  // ---- Customers and suppliers ----
  out.pFrame = await show("parties", I.QAB); out.pList = body();
  await click({ bkParty: "300-A0001" }); out.pParty = body();
  await click({ bkDoc: "IV-0001", bkKey: "s|IV-0001" }); out.pDoc = body();
  await click({ bkPartyBack: "1" }); out.pBack = body();
  await click({ bkSide: "suppliers" }); out.pSup = body(); out.pSide = run("state.parties.side");
  run(`state.parties.side = "customers"`); out.pKept = await show("parties", I.QAK); out.pKeptBody = body();
  // ---- Statutory payables ----
  out.sFrame = await show("statutory", I.QAB); out.sBody = body(); out.sExcel = el("bk-excel").getAttribute("href");
  const fold = (out.sBody.match(/data-st-fold="(\d+)"/) || [])[1];
  if (fold) { await click({ stFold: fold }); out.sUnfold = body(); out.sFoldFocus = focused; }
  await click({ bkDoc: "JV2604-001", bkKey: (out.sBody.match(/data-bk-key="([^"]*JV2604-001)"/) || [])[1] || "" }); out.sDoc = body();
  out.sNew = await show("statutory", I.QAN); out.sNewBody = body();
  await click({ stUseOne: "net|420-2001" }, "bsx-use-net-420-2001"); await pause(); out.sUsed = body(); out.sPosted = posted.slice();
  await click({ stSetup: "1" }); out.sSetupView = run("state.view + ' ' + state.setup.kind");
  await show("statutory", I.QAB);
  await click({ stPay: `${fx.pay} 2026-05` }); out.sPayView = run("JSON.stringify({ view: state.view, open: state.openPayment, month: state.month })");
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
node = shutil.which("node")
o = None
if not node:
    print("SKIPPED the page checks: Node.js isn't installed")
else:
    run_ = subprocess.run([node, str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True, encoding="utf-8", timeout=180)
    o = json.loads(run_.stdout) if run_.returncode == 0 and run_.stdout.strip() else None
    check("the page script ran", o is not None, run_.stderr[-1500:])

if o:
    # ---- Books ----
    B = o["bFrame"]
    check("Books writes its own frame: the head, the period bar with This financial year to date and Excel, and four tabs",
          'id="booksView"' in B and ">Books</h1>" in B and 'data-bk-year="1"' in B and 'id="bk-excel"' in B
          and all(f'data-bk-tab="{k}"' in B for k in ("tb", "ledger", "pl", "bs")) and 'data-bk-tab="parties"' not in B and 'data-bk-tab="statutory"' not in B, B[:1500])
    check("the trial balance with its pill: Balances", "Trial balance, 1 Jan 2026 to 30 Jun 2026" in o["bTb"] and '<span class="pill ok">Balances</span>' in o["bTb"], o["bTb"][:800])
    check("...its rows open each account's ledger, each figure labelled for the narrow screen",
          'data-bk-acct="310-1000"' in o["bRows"] and 'data-label="Closing debit"' in o["bRows"], o["bRows"][:500])
    check("...the From and To read back from the server's dates", (o["bFrom"], o["bTo"]) == ("2026-01-01", "2026-06-30"), (o["bFrom"], o["bTo"]))
    check("the Excel link is the report shown, for its dates", not o["bExcelHidden"] and o["bExcel"] and o["bExcel"].startswith("/api/export/books/trial-balance.xlsx?")
          and "from=2026-01-01" in o["bExcel"] and "to=2026-06-30" in o["bExcel"] and "rollup=1" in o["bExcel"], o["bExcel"])
    check("an Excel file the server couldn't make is said in place, under the bar, and the report stays",
          "The Excel file couldn't be made" in o["bXl"] and 'role="alert"' in o["bXl"] and "<!doctype" not in o["bXl"] and o["bAfterXl"] == o["bTb"], o["bXl"][:400])
    check("...and dismissed, the focus back on Excel", o["bXlShut"] == "" and o["bXlFocus"] == "bk-excel", (o["bXlShut"], o["bXlFocus"]))
    check("an account's code opens the General ledger on that account", o["bLedgerTab"] == "ledger 310-1000" and "General ledger, 1 Jan 2026 to 30 Jun 2026" in o["bLedger"]
          and 'data-label="Balance"' in o["bLedger"], o["bLedger"][:600])
    check("a doc no. opens its lines under its row (the document pop-up), and the page says so",
          'aria-label="The account lines of OR-0001"' in o["bDocOpen"] and 'aria-expanded="true"' in o["bDocOpen"] and o["bDocSay"] == "Lines of OR-0001 shown below its row.", o["bDocSay"])
    check("...and clicked again closes them", 'aria-label="The account lines of OR-0001"' not in o["bDocShut"])
    check("the Profit and loss and Balance sheet tabs", "Profit and loss, 1 Jan 2026 to 30 Jun 2026" in o["bPl"] and "Balance sheet at 30 Jun 2026" in o["bBs"], (o["bPl"][:300], o["bBs"][:300]))
    check("a trial balance with an opening missing: the grey Can't be totalled pill",
          '<span class="pill grey">Can&#39;t be totalled</span>' in o["bUnknown"] or "<span class=\"pill grey\">Can't be totalled</span>" in o["bUnknown"], o["bUnknown"][:900])
    check("an empty trial balance (a chart with nothing fetched): no pill at all",
          "pill ok" not in o["bEmpty"] and "pill bad" not in o["bEmpty"] and "totalled" not in o["bEmpty"] and "Trial balance, " in o["bEmpty"], o["bEmpty"][:900])
    check("a refusal is said in place, in the server's words", "From is after To" in o["bRefused"] and "banner warn" in o["bRefused"], o["bRefused"][:400])
    check("a server error is the error state, with its own reason and Try again",
          "Couldn" in o["bError"] and "<p>The server could not read the records (made-up)." in o["bError"] and "data-retry" in o["bError"], o["bError"][:600])
    check("one date style: the server's 01/10/2026 is written 1 Oct 2026", o["dates"] == "Kept from 1 Oct 2026 to 31 Oct 2026, read 5 Nov 2026.", o["dates"])
    check("a company kept here with nothing posted: No books yet, saying its books come later, no button to a page not built, and no Excel",
          "No books yet" in o["bKeptBody"] and "Books for a company kept here come later" in o["bKeptBody"]
          and "Opening balances in Journals" not in o["bKeptBody"] and "Book a statement line" not in o["bKeptBody"] and o["bKeptExcel"], o["bKeptBody"][:600])
    # ---- Customers and suppliers ----
    check("Customers and suppliers is its own page, with the period bar and both sides",
          ">Customers and suppliers</h1>" in o["pFrame"] and 'data-bk-year="1"' in o["pFrame"] and 'data-bk-side="customers"' in o["pList"]
          and 'data-bk-side="suppliers"' in o["pList"] and 'data-bk-party="300-A0001"' in o["pList"], o["pList"][:600])
    check("a code opens its statement, with All customers to go back", "Still open at" in o["pParty"] and 'data-bk-party-back="1"' in o["pParty"], o["pParty"][:600])
    check("...a doc no. on it opens its lines", 'aria-label="The account lines of IV-0001"' in o["pDoc"])
    check("...and back, the list again", 'data-bk-party="300-A0001"' in o["pBack"])
    check("the suppliers side", o["pSide"] == "suppliers" and 'data-bk-party="400-S0001"' in o["pSup"] and "Suppliers, " in o["pSup"], o["pSup"][:400])
    check("a company kept here with nothing posted: No balances, its books to come later, no Sales and Purchases button (review R54)",
          "No balances" in o["pKeptBody"] and "Books for a company kept here come later" in o["pKeptBody"] and ">Sales and Purchases</a>" not in o["pKeptBody"] and "accounting/sales" not in o["pKeptBody"], o["pKeptBody"][:400])
    # ---- Statutory payables ----
    sb = o["sBody"]
    check("Statutory payables is its own page with the period bar and the check's Excel",
          ">Statutory payables</h1>" in o["sFrame"] and o["sExcel"] and o["sExcel"].startswith("/api/export/books/statutory-payables.xlsx?"), o["sExcel"])
    order = [m for m in re.findall(r'<h3 id="bsx-c-[^"]+">([^<]+)', sb)]
    check("a card per authority in the board's order: Net salaries payable first, the kinds not set up in their places",
          [x.strip() for x in order] == ["Net salaries payable", "EPF (KWSP)", "SOCSO (PERKESO)", "EIS (SIP)", "Lindung 24 Jam (SKBBK)", "PCB (LHDN)", "Zakat", "HRDF"], order)
    check("...each kind with no account says Not set up, with Go to Setup", sb.count('<span class="pill grey">Not set up</span>') == 6
          and 'aria-label="Go to Setup › Statutory accounts for Zakat"' in sb, sb.count("Not set up"))
    check("Net salaries payable: Payroll month and Net pay, due by the 7th (s.19), and April's net pay Not paid in full",
          ">Payroll month</th>" in sb and ">Net pay</th>" in sb and "due by the 7th of the next month (s.19)" in sb and "Not paid in full" in sb
          and "Net pay for April 2026: RM 500.00 of it is still unpaid." in sb, sb[:200])
    check("months before the first month tracked (January to March) fold into one line", "Show January to March 2026 (3 months)" in sb, sb[:200])
    check("...which opens them", o.get("sUnfold") and "Hide January to March 2026 (3 months)" in o["sUnfold"] and o["sFoldFocus"] and o["sFoldFocus"].startswith("bsx-fold-"))
    check("a tracker payment linked to the voucher: Agrees, and Open the payment", f'data-st-pay="{fixture["pay"]} 2026-05"' in sb and "Agrees" in sb)
    check("each row labelled for the narrow screen", 'data-label="Status"' in sb and 'data-label="Net pay"' in sb and 'data-label="Withheld"' in sb)
    check("an entry on the net pay account that isn't a payroll journal is listed apart, as Other entries on this account, and May isn't Short",
          "Other entries on this account (1)" in sb and '<span class="mono"><span class="nb">JV2605-009</span></span>' in sb and "the check leaves them out" in sb
          and "Net pay for May 2026: RM" not in sb, sb[sb.find("Other entries") - 200:sb.find("Other entries") + 600] if "Other entries" in sb else sb[:300])
    check("a document's lines open under its row on the check too", "The account lines of JV2604-001" in o["sDoc"], o["sDoc"][:200])
    nb = o["sNewBody"]
    check("nothing confirmed: the suggestions from the chart, each with Use this account, and Use these accounts",
          "Nothing is checked yet" in nb and 'data-st-use-one="net|420-2001"' in nb and 'data-st-use-one="zakat|420-1006"' in nb and 'data-st-use="1"' in nb
          and "Its name says SALARY PAYABLE." in nb, nb[:900])
    check("Use this account asks the server for that one suggestion only, then shows the check with it",
          [p for p in o["sPosted"] if p["path"].startswith("/api/statutory")] == [{"path": "/api/statutory/use-suggested", "body": {"entity_id": ids["QAN"], "kind": "net", "payable_code": "420-2001"}}]
          and "Net salaries payable" in o["sUsed"] and "Use the rest" in o["sUsed"], (o["sPosted"], o["sUsed"][:600]))
    check("Go to Setup opens Setup › Statutory accounts", o["sSetupView"] == "setup statutory_accounts", o["sSetupView"])
    check("Open the payment opens it on the payments register", json.loads(o["sPayView"])["view"] == "entity", o["sPayView"])

# ---------- Setup › Statutory accounts and the narrow screen ----------
st = types["kinds"]["statutory_accounts"]
check("Setup › Statutory accounts offers the new kinds and says where they are checked",
      ["net", "Net salaries payable"] in next(f for f in st["fields"] if f["key"] == "kind")["options"]
      and ["zakat", "Zakat"] in next(f for f in st["fields"] if f["key"] == "kind")["options"]
      and "Accounting › Statutory payables" in st.get("checked_on", ""), st.get("checked_on"))
css = (Path(__file__).resolve().parents[1] / "static" / "app.css").read_text(encoding="utf-8")
narrow = css[css.find("@media (max-width: 640px) {\n  .bk-bar") if "@media (max-width: 640px) {\n  .bk-bar" in css else css.find("@media (max-width: 640px) {\r\n  .bk-bar"):]
check("on a narrow screen the trial balance, the general ledger and the statutory tables become a card per row, each figure with its label",
      "table.bk-tb, table.bk-gl, table.st-table { display: block; }" in narrow and "content: attr(data-label)" in narrow, narrow[:300])
readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "accounting_pages_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
