r"""The Overview's two charts (hrp/bookcharts.py, the Overview card charts, static/js/pages/ovcharts.js), on made-up
records only.

The server part runs the app on a temporary records folder (Flask's test client) and holds the charts to the reports:
each month's income and expenses are the profit and loss account's for that month, income less expenses is its net
profit or loss after tax, the totals are its totals, and each bank balance is the balance sheet's at that month end. The
period is the financial year that holds the month on show, up to the latest data. Companies: one kept in SQL whose year
starts in April, with two bank accounts, an overdrawn month end, a month whose income is negative (a reclassification),
appropriation, and nothing after September; one whose journal has a gap; one with no opening balance; one with a bank
account with no G/L code; one with a US dollar account; one with nothing fetched; one kept here with nothing posted; two
(kept in SQL and kept here) with a second bank account never used; and one whose journal was read before a post-dated
line in it.

The page part runs the page script in Node against a small stand-in for the page (as overview_cards_test does): the two
charts under the Accounting cards, their period, summaries, columns, legend, closed tables and Open Books links, a pair
per company with All companies, Nothing to show yet, a read that fails and Try again, the other cards not waiting, the
bank account picker where there is no total, the arrow keys and Escape, and Books without a Charts tab.

Run: .venv\Scripts\python -m synthetic_tests.overview_charts_test
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-ov-charts-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import bookcharts, config, db, ledger, overview as ov  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file


def bank(label, number, currency="MYR"):
    return {"label": label, "bank": "Example Bank", "number": number, "currency": currency}


CODES = ("CHA", "CHG", "CHN", "CHC", "CHF", "CHE", "CHK", "CHU", "CHL", "CHH")
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "CHA", "name": "Tindleford Charts Sdn Bhd", "accounts": [bank("Main", "000-901"), bank("Second", "000-902")]},
    {"code": "CHG", "name": "Tindleford Gap Sdn Bhd", "accounts": [bank("Main", "000-903")]},
    {"code": "CHN", "name": "Tindleford No Opening Sdn Bhd", "accounts": [bank("Main", "000-904")]},
    {"code": "CHC", "name": "Tindleford No Code Sdn Bhd", "accounts": [bank("Main", "000-905"), bank("Savings", "000-906")]},
    {"code": "CHF", "name": "Tindleford Dollar Sdn Bhd", "accounts": [bank("Main", "000-907"), bank("Dollar", "000-908", "USD")]},
    {"code": "CHE", "name": "Tindleford Empty Sdn Bhd", "accounts": [bank("Main", "000-909")]},
    {"code": "CHK", "name": "Tindleford Kept Sdn Bhd", "uses_sql": False, "accounts": [bank("Main", "000-910")]},
    {"code": "CHU", "name": "Tindleford Unused Sdn Bhd", "accounts": [bank("Main", "000-911"), bank("Spare", "000-912")]},
    {"code": "CHL", "name": "Tindleford Later Sdn Bhd", "accounts": [bank("Main", "000-913")]},
    {"code": "CHH", "name": "Tindleford Here Sdn Bhd", "uses_sql": False, "accounts": [bank("Main", "000-914"), bank("Spare", "000-915")]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail:
            print("     " + str(detail)[:900])


def S(rm):
    return int(round(rm * 100))


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def get(path, expect=200):
    r = c.get(BASE + path, headers=H)
    assert r.status_code == expect, (path, r.status_code, r.data[:500])
    return r.get_json()


meta = get("/api/meta")
ids = {e["code"]: e["id"] for e in meta["entities"]}
CHA, CHG, CHN, CHC, CHF, CHE, CHK, CHU, CHL, CHH = (ids[x] for x in CODES)
CHART = [("100-0000", "SHARE CAPITAL", "equity", None, "CP"), ("150-0000", "RETAINED EARNINGS", "equity", None, "RE"),
         ("180-0000", "DIVIDEND", "equity", None, "AP"), ("310-1000", "BANK-EXAMPLE ONE", "asset", "bank", "CA"),
         ("310-2000", "BANK-EXAMPLE TWO", "asset", "bank", "CA"), ("410-0000", "TAX PAYABLE", "liability", None, "CL"),
         ("500-0000", "SALES", "income", None, "SL"), ("530-0000", "RENTAL INCOME", "income", None, "OI"),
         ("600-0000", "PURCHASES", "expense", None, "CO"), ("900-0000", "OFFICE EXPENSES", "expense", None, "EP"),
         ("950-0000", "INCOME TAX", "expense", None, "TX")]
con = db.connect()
con.arm("user", "test: the made-up books")
for e in ids.values():
    for a in CHART:
        if e in (CHG, CHN, CHC, CHE, CHL) and a[0] == "310-2000":
            continue  # these have one bank account in the chart
        con.execute("INSERT INTO gl_accounts (entity_id, code, name, type, special, sql_type) VALUES (?, ?, ?, ?, ?, ?)", (e, *a))
    con.execute("UPDATE entities SET fy_start = 4 WHERE id = ?", (e,))
for e, label, code in ((CHA, "Main", "310-1000"), (CHA, "Second", "310-2000"), (CHG, "Main", "310-1000"), (CHN, "Main", "310-1000"),
                       (CHC, "Main", "310-1000"), (CHF, "Main", "310-1000"), (CHF, "Dollar", "310-2000"), (CHK, "Main", "310-1000"),
                       (CHU, "Main", "310-1000"), (CHU, "Spare", "310-2000"), (CHL, "Main", "310-1000"),
                       (CHH, "Main", "310-1000"), (CHH, "Spare", "310-2000")):
    con.execute("UPDATE accounts SET gl_code = ? WHERE entity_id = ? AND label = ?", (code, e, label))


def company(eid, spans, openings=True, docs=()):
    """A company kept in SQL: its trial balance's openings at 1 April 2025 (or none), the journals read and their lines."""
    imp = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'x.xlsx', ?, 0, 0)",
                      (eid, db.now())).lastrowid
    if openings:
        tb = ledger.new_batch(con, eid, origin="sql", report="trial_balance", sql_import_id=imp, file_name="tb.xlsx",
                              period_from="2025-04-01", period_to="2025-04-30")
        ledger.put_openings(con, eid, tb, "2025-04-01", "sql_tb", [{"code": "310-1000", "dr_sen": S(1000), "cr_sen": 0},
                                                                 {"code": "100-0000", "dr_sen": 0, "cr_sen": S(1000)}], True)
    for a, b in spans:
        batch = ledger.new_batch(con, eid, origin="sql", report="journal", sql_import_id=imp, file_name="jot.xlsx", period_from=a,
                                 period_to=b, period_source="printed", sections=[{"label": "Bank Journal", "book": "bank"}])
        for no, d, lines in docs:
            if a <= d <= b:
                ledger.put_document(con, eid, batch, {"doc_no": no, "doc_date": d, "book": "bank", "lines": [
                    {"code": k, "dr_sen": S(dr), "cr_sen": S(cr)} for k, dr, cr in lines]})


company(CHA, [("2025-04-01", "2025-09-30")], docs=[
    ("OR-1", "2025-04-10", [("310-1000", 5000, 0), ("500-0000", 0, 5000)]),
    ("PV-1", "2025-04-20", [("600-0000", 1200, 0), ("310-1000", 0, 1200)]),
    ("PV-2", "2025-05-12", [("900-0000", 9000.55, 0), ("310-1000", 0, 9000.55)]),      # May ends overdrawn
    ("OR-2", "2025-06-03", [("310-2000", 700, 0), ("530-0000", 0, 700)]),
    ("JV-1", "2025-07-15", [("500-0000", 2000, 0), ("150-0000", 0, 2000)]),           # July's income is negative
    ("OR-3", "2025-08-08", [("310-1000", 8000, 0), ("500-0000", 0, 8000)]),
    ("JV-2", "2025-08-31", [("950-0000", 450, 0), ("410-0000", 0, 450)]),
    ("JV-3", "2025-09-30", [("180-0000", 300, 0), ("310-1000", 0, 300)]),             # appropriation: in neither bar
])
GAP = [("OR-1", "2025-04-10", [("310-1000", 100, 0), ("500-0000", 0, 100)]), ("OR-2", "2025-06-10", [("310-1000", 200, 0), ("500-0000", 0, 200)])]
company(CHG, [("2025-04-01", "2025-04-30"), ("2025-06-01", "2025-06-30")], docs=GAP)
company(CHN, [("2025-04-01", "2025-06-30")], openings=False, docs=GAP)
company(CHC, [("2025-04-01", "2025-06-30")], docs=GAP)
company(CHF, [("2025-04-01", "2025-06-30")], docs=GAP)
company(CHU, [("2025-04-01", "2025-06-30")], docs=GAP)
company(CHL, [("2025-04-01", "2026-03-31")], docs=[GAP[0], ("OR-9", "2025-09-30", [("310-1000", 50, 0), ("500-0000", 0, 50)])])
con.execute("UPDATE ledger_batches SET read_at = '2025-06-05T09:00:00' WHERE entity_id = ? AND report = 'journal'", (CHL,))
kept = ledger.new_batch(con, CHH, origin="here", report="entered")
ledger.put_document(con, CHH, kept, {"doc_no": "OR-1", "doc_date": "2025-04-10", "book": "bank", "origin": "here", "lines": [
    {"code": "310-1000", "dr_sen": S(100), "cr_sen": 0}, {"code": "500-0000", "dr_sen": 0, "cr_sen": S(100)}]})
con.commit()
con.disarm()
con.close()

M = "2025-06"  # the month on show: its financial year is April 2025 to March 2026
INCOME, EXPENSES = ("sales", "other_income"), ("cost_of_sales", "expenses", "taxation")


def card(eid, month=M):
    return get(f"/api/overview/charts?month={month}&entity_id={eid}")["companies"][0]


def pl(eid, a, b):
    f = get(f"/api/books/profit-and-loss?entity={eid}&from={a}&to={b}")["figures"]
    return (sum(f[k][0] for k in INCOME), sum(f[k][0] for k in EXPENSES), f["after_tax"][0])


def bs(eid, as_at, code):
    rows = [r for b in get(f"/api/books/balance-sheet?entity={eid}&as_at={as_at}")["blocks"] for r in b.get("rows", [])]
    return next((r["amounts"][0] for r in rows if r["code"] == code and r["kind"] == "account"), 0)


def direct(eid, month=M, today=date(2025, 12, 1)):
    con_ = db.connect()
    try:
        return bookcharts.charts(con_, eid, month, today)
    finally:
        con_.close()


# ---------- the period ----------
d = card(CHA)
Ms = d["months"]
check("the financial year that holds the month on show (from April), up to the latest data: April to September 2025",
      (d["from"], d["upto"], d["year_to"], d["fy_start"]) == ("2025-04-01", "2025-09-30", "2026-03-31", 4)
      and [m["month"] for m in Ms] == [f"2025-{n:02d}" for n in range(4, 10)], (d["from"], d["upto"], [m["month"] for m in Ms]))
check("...any month of that year gives the same", card(CHA, "2025-04") == d and card(CHA, "2026-03") == d)
later = get(f"/api/overview/charts?month=2026-04&entity_id={CHA}")["companies"][0]
check("a year with nothing kept in it says so, with no chart", later.get("empty") == "Nothing kept for the financial year from April 2026" and "months" not in later, later)
before = card(CHA, "2025-03")
check("an earlier year runs to its own end, its months not read said as missing, never 0",
      (before["from"], before["upto"]) == ("2024-04-01", "2025-03-31") and all(m["state"] == "missing" and m["income_sen"] is None and m["why"] for m in before["months"]), before["months"][:2])
check("...with no total of nothing either", set(before["totals"].values()) == {None}, before["totals"])

# ---------- the figures are the reports' ----------
wrong = [(m["month"], (m["income_sen"], m["expense_sen"], m["net_sen"]), pl(CHA, m["from"], m["to"])) for m in Ms
         if (m["income_sen"], m["expense_sen"], m["net_sen"]) != pl(CHA, m["from"], m["to"])]
check("each month's income, expenses and net are the Profit and loss account's for that month", not wrong, wrong)
check("...and income less expenses is the net, every month", all(m["state"] == "ok" and m["income_sen"] - m["expense_sen"] == m["net_sen"] for m in Ms))
tot = d["totals"]
check("the totals are the Profit and loss account's for the period, and the months add up to them",
      (tot["income_sen"], tot["expense_sen"], tot["net_sen"]) == pl(CHA, "2025-04-01", "2025-09-30")
      and all(sum(m[k] for m in Ms) == tot[k] for k in tot), (tot, pl(CHA, "2025-04-01", "2025-09-30")))
check("a reclassification leaves July's income below 0, as it is", Ms[3]["income_sen"] == -S(2000), Ms[3])
check("appropriation is in neither: September has no expense", (Ms[5]["income_sen"], Ms[5]["expense_sen"]) == (0, 0), Ms[5])
check("tax is an expense", Ms[4]["expense_sen"] == S(450), Ms[4])
cash = d["cash"]
one, two = cash["accounts"]
check("both bank accounts, by their G/L codes and Setup labels", [(a["code"], a["labels"]) for a in cash["accounts"]] == [("310-1000", ["Main"]), ("310-2000", ["Second"])] and not cash["no_code"], cash["accounts"])
wrong = [(a["code"], p["as_at"], p["sen"], bs(CHA, p["as_at"], a["code"])) for a in cash["accounts"] for p in a["points"]
         if p["sen"] != bs(CHA, p["as_at"], a["code"])]
check("each month end's bank balance is the Balance sheet's at that day", not wrong, wrong)
check("May ends overdrawn", one["points"][1]["sen"] == S(1000 + 5000 - 1200 - 9000.55), one["points"][1])
check("the total of two ringgit accounts is their sum", [p["sen"] for p in cash["total"]] == [x["sen"] + y["sen"] for x, y in zip(one["points"], two["points"])], cash["total"])
check("the check is the Profit and loss account's own", d["reconciles"] is True, d["reconciles"])
every = get(f"/api/overview/charts?month={M}")["companies"]
told = json.dumps(every)
bad = [w for w in ("BANK-EXAMPLE", "Example Bank", "000-9", "Sdn Bhd", "OFFICE EXPENSES", "OR-1", '"name"', '"description"') if w in told]
check("the card names no account holder, bank account number, document or ledger account: totals, codes and Setup labels only", not bad, bad)

mid = direct(CHA, today=date(2025, 9, 15))
check("a month still running is to date", mid["months"][5]["part"] == "to date" and mid["upto"] == "2025-09-15" and mid["months"][4]["part"] is None, mid["months"][5])
late = direct(CHL)
check("a post-dated line doesn't make the months after the journal was read complete",
      late["upto"] == "2025-09-30" and [m["state"] for m in late["months"]] == ["ok", "ok", "missing", "missing", "missing", "incomplete"]
      and [p["state"] for p in late["cash"]["accounts"][0]["points"]] == ["ok", "ok"] + ["incomplete"] * 4,
      ([m["state"] for m in late["months"]], [p["state"] for p in late["cash"]["accounts"][0]["points"]]))
whole = db.connect()
whole.arm("user", "test: a journal printed to the year's end, read in September")
whole.execute("UPDATE ledger_batches SET period_to = '2026-03-31', read_at = '2025-09-05T09:00:00' WHERE entity_id = ? AND report = 'journal'", (CHL,))
whole.commit()
whole.disarm()
whole.close()
ran = direct(CHL)
check("a journal printed to the year's end draws nothing after the latest thing in it", ran["upto"] == "2025-09-30" and len(ran["months"]) == 6, ran["upto"])

# ---------- missing data is said, never drawn as 0 ----------
g = card(CHG)
check("a month the journal wasn't read for is missing, not 0",
      [m["state"] for m in g["months"]] == ["ok", "missing", "ok"] and g["months"][1]["income_sen"] is None and "not been read" in g["months"][1]["why"], g["months"])
check("...and the bank balances after the gap say they may be incomplete",
      [p["state"] for p in g["cash"]["accounts"][0]["points"]] == ["ok", "incomplete", "incomplete"], g["cash"]["accounts"][0]["points"])
check("...for one reason, so the months are listed together", len({p["why"] for p in g["cash"]["accounts"][0]["points"][1:]}) == 1)
for eid, how, month in ((CHU, "kept in SQL", M), (CHH, "kept here", M)):
    u = direct(eid, month)
    used, spare = u["cash"]["accounts"]
    check(f"a bank account never used holds nothing and doesn't blank the total ({how})",
          [(p["sen"], p["state"]) for p in spare["points"]] == [(0, "ok")] * len(u["months"]) and bs(eid, u["upto"], "310-2000") == 0
          and [p["sen"] for p in u["cash"]["total"]] == [p["sen"] for p in used["points"]] and None not in [p["sen"] for p in used["points"]],
          (used["points"], spare["points"], u["cash"]["total"]))
typo = db.connect()
typo.arm("user", "test: a G/L code that is not in the chart")
typo.execute("UPDATE accounts SET gl_code = '310-9999' WHERE entity_id = ? AND label = 'Spare'", (CHU,))
typo.commit()
typo.disarm()
typo.close()
wrong_code = direct(CHU)["cash"]
check("...while a G/L code that is not in the chart is not taken to hold nothing",
      all(p["sen"] is None and p["state"] == "missing" for p in wrong_code["accounts"][1]["points"]), wrong_code["accounts"])
n = card(CHN)
check("with no opening balance the bank balance can't be shown, and says so",
      all(p["sen"] is None and p["state"] == "unknown" and "No opening balance" in p["why"] for p in n["cash"]["accounts"][0]["points"]),
      n["cash"]["accounts"][0]["points"])
check("...and the books are not said to reconcile", n["reconciles"] is not True, n["reconciles"])
nc = card(CHC)
check("a bank account with no G/L code is named", nc["cash"]["no_code"] == ["Savings"] and [a["code"] for a in nc["cash"]["accounts"]] == ["310-1000"], nc["cash"])
fx_ = card(CHF)
check("a US dollar account stops a total being shown, named by its Setup label",
      fx_["cash"]["total"] is None and "Dollar is a USD account" in fx_["cash"]["total_why"] and "310-" not in fx_["cash"]["total_why"], fx_["cash"]["total_why"])
check("a company with nothing fetched says so, with nothing to draw", card(CHE).get("empty") == ov.NO_SQL, card(CHE))
check("a company kept here has no books on the Overview, as for Profit or loss", card(CHK).get("empty") == "No books yet" and card(CHH).get("empty") == "No books yet")
get(f"/api/overview/charts?month=2025-13&entity_id={CHA}", 400)
check("the Books page has no charts route", c.get(BASE + f"/api/books/charts?entity={CHA}", headers=H).status_code == 404)

# ---------- the page ----------
routes = {"/api/meta": meta, "/api/audit/status?quick=1": {"ok": True}}
SCOPES = (None, CHA, CHE, CHF, CHG, CHN, CHC)
for scope in SCOPES:
    q = f"month={M}" + (f"&entity_id={scope}" if scope else "")
    for k in ov.CARDS:
        routes[f"/api/overview/{k}?{q}"] = get(f"/api/overview/{k}?{q}")
    routes[f"/api/overview/rollover?{q}"] = get(f"/api/overview/rollover?{q}")
    routes["/api/next" + (f"?entity_id={scope}" if scope else "")] = {"today": date.today().isoformat(), "items": [], "older_open_months": [], "next_due": None}
fx = tmp / "fixture.json"
fx.write_text(json.dumps({"ids": ids, "routes": routes, "month": M}), encoding="utf-8")

PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, docListeners = {}, asked = [], focused = [], delay = {};
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, classList: { add() {}, remove() {}, contains() { return false; }, toggle() {} },
  setAttribute() {}, getAttribute() { return null; }, removeAttribute() {}, focus() { focused.push(id); }, scrollIntoView() {}, remove() {}, querySelectorAll() { return []; }, querySelector() { return null; },
  addEventListener() {}, contains() { return false; } };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], addEventListener(t, f) { (docListeners[t] ||= []).push(f); }, activeElement: null };
async function fetch(path) {
  asked.push(path);
  if (delay[path]) await new Promise(res => setTimeout(res, delay[path]));
  const r = fx.routes[path];
  if (r === undefined) return { ok: false, status: 500, json: async () => ({ error: "not stubbed: " + path }) };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(r)) };
}
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: {} });
const run = code => vm.runInContext(code, ctx);
const pause = () => new Promise(r => setTimeout(r, 30));
const fire = async (type, ev) => { for (const f of docListeners[type] || []) await f({ preventDefault() {}, stopPropagation() {}, ...ev }); };
const out = {}, I = fx.ids;
const charts = () => el("ov-c-charts").innerHTML + (el("ov-g-charts").hidden ? "" : el("ov-g-charts").innerHTML);
const set = scope => run(`state.view = "overview"; state.entity = ${scope || I.CHA}; state.month = "${fx.month}"; state.day = dayKey(); state.addr = { all: ${!scope}, id: null, params: {} }`);
const show = async scope => { set(scope); await run("render()"); await run("OV.done"); return { main: el("main").innerHTML, charts: charts(), grouped: !el("ov-g-charts").hidden, count: el("ov-nothing-n").textContent }; };
const path = (k, scope) => `/api/overview/${k}?month=${fx.month}` + (scope ? `&entity_id=${scope}` : "");
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await pause();
  asked.length = 0; out.cha = await show(I.CHA); out.asked = asked.slice();
  await fire("toggle", { target: { dataset: { chData: `ie-${I.CHA}` }, open: true } }); out.open = (await show(I.CHA)).charts;
  await fire("toggle", { target: { dataset: { chData: `ie-${I.CHA}` }, open: false } });
  out.all = await show(null);
  for (const k of ["CHE", "CHF", "CHG", "CHN", "CHC"]) out[k] = await show(I[k]);
  // the account picked where there is no total
  await show(I.CHF); focused.length = 0;
  await fire("change", { target: { dataset: { chAcct: String(I.CHF) }, value: "310-2000" } }); out.second = { html: charts(), focused: focused.slice() };
  // the keys along the months
  const cols = [0, 1, 2].map(i => ({ dataset: { chCol: String(i) }, tabIndex: i ? -1 : 0, focused: false, hushed: false, focus() { this.focused = true; },
    classList: { add: () => { cols[i].hushed = true; }, remove() {} } }));
  cols.forEach(x => x.parentNode = { querySelectorAll: () => cols });
  await fire("keydown", { target: cols[0], key: "ArrowRight" }); out.arrow = [cols[0].tabIndex, cols[1].tabIndex, cols[1].focused];
  await fire("keydown", { target: cols[1], key: "End" }); out.end = cols[2].focused;
  await fire("keydown", { target: cols[2], key: "Escape" }); out.escape = cols[2].hushed;
  out.tip = run("[chTipLeft(100, 28, 180, 90, 266), chTipLeft(328, 28, 180, 90, 266), chTipLeft(200, 28, 100, 90, 266)]");
  // the cards don't wait for the charts
  delay[path("charts", I.CHE)] = 300; set(I.CHE); await run("render()"); await pause(); await pause();
  out.waiting = { charts: el("ov-c-charts").innerHTML, pl: el("ov-c-pl").innerHTML + el("ov-g-pl").innerHTML, count: el("ov-nothing-n").textContent };
  await run("OV.done"); out.waited = el("ov-nothing-n").textContent;
  delete delay[path("charts", I.CHE)];
  // a read that fails, and Try again
  const kept = fx.routes[path("charts", I.CHA)]; delete fx.routes[path("charts", I.CHA)];
  out.failed = await show(I.CHA); out.failed_pl = el("ov-c-pl").innerHTML;
  fx.routes[path("charts", I.CHA)] = kept; asked.length = 0; focused.length = 0;
  await run(`ovRetry("charts")`); out.retried = { html: charts(), asked: asked.slice(), focused: focused.slice() };
  // a figure that doesn't reconcile is said
  fx.routes[path("charts", I.CHA)] = { ...kept, companies: [{ ...kept.companies[0], reconciles: false }] };
  out.unreconciled = (await show(I.CHA)).charts;
  out.books = run(`JSON.stringify([BOOKS_TABS_SHOWN.map(t => t[0]), cleanParams("books", { tab: "charts" })])`);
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
    got = subprocess.run([node, str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True, encoding="utf-8", timeout=180)
    o = json.loads(got.stdout) if got.returncode == 0 and got.stdout.strip() else None
    check("the page script ran", o is not None, got.stderr[-1500:])

if o:
    main, b = o["cha"]["main"], o["cha"]["charts"]
    check("the charts sit in the Accounting section, under its cards, before HR",
          main.index('id="ov-row-accounting"') < main.index('id="ov-g-suppliers"') < main.index('id="ov-c-charts"') < main.index('id="ov-hr"'))
    check("...read on their own route, asked for last", [x for x in o["asked"] if x.startswith("/api/overview/")][-1] == f"/api/overview/charts?month={M}&entity_id={CHA}", o["asked"])
    check("two cards, Cash position and Income and expenses, each saying the period",
          ">Cash position</h3>" in b and ">Income and expenses</h3>" in b and b.count("1 Apr 2025 to 30 Sep 2025, financial year from April") == 2, b[:900])
    check("...each with a one-line summary", "RM 4,199 at 30 Sep 2025 · lowest RM 4,201 overdrawn in May 2025" in b
          and "Income RM 11,700 · expenses RM 10,651 · net profit RM 1,049" in b, re.findall(r'<p class="ch-sum">([^<]*)', b))
    check("...a column per month that can be focused, one in each chart's tab order", b.count('data-ch-col="') == 12 and b.count('tabindex="0" aria-label=') == 2, b.count('data-ch-col="'))
    check("...each column saying its figures in words", "Jul 2025. Income -RM 2,000.00. Expenses RM 0.00. Net loss RM 2,000.00" in b and "May 2025. RM 4,200.55 overdrawn at 31 May 2025" in b)
    check("...a legend that doesn't lean on colour, and a note on the bar below 0",
          "Income (left bar, solid)" in b and "Expenses (right bar, striped)" in b and "All 2 bank accounts together" in b and "A bar below the 0 line" in b)
    check("...and the figures as a table, closed", b.count("Figures as a table") == 2 and "<details class=\"ch-data\" data-ch-data=\"cash-%d\">" % CHA in b and "(2,000.00)" in b)
    check("a table left open stays open", 'data-ch-data="ie-%d" open>' % CHA in o["open"])
    check("Open Books goes to the balance sheet and the profit and loss of the same dates",
          'href="#/CHA/accounting/books?tab=bs&amp;from=2025-04-01&amp;to=2025-09-30"' in b and 'href="#/CHA/accounting/books?tab=pl&amp;from=2025-04-01&amp;to=2025-09-30"' in b
          and 'id="ov-link-charts"' in b and b.count("Open Books") == 2, re.findall(r'href="([^"]+)"', b))
    check("one company: no code chip and no picker where the accounts have a total", "ov-chip" not in b and "<select" not in b)
    al = o["all"]["charts"]
    drawn = re.findall(r'<span class="ov-chip" aria-hidden="true">(\w+)</span>', al)
    check("All companies: a pair for each company with books, each naming its company, none added together",
          drawn == [x for x in ("CHA", "CHG", "CHN", "CHC", "CHF", "CHU", "CHL") for _ in range(2)] and al.count('id="ov-link-charts"') == 1, drawn)
    check("...and those without are named under them, with why",
          "No charts for CHE: Nothing fetched from SQL yet; CHK: No books yet; CHH: No books yet." in al, al[-300:])
    e = o["CHE"]
    check("a company with nothing to draw is listed under Nothing to show yet, with its words and link, and no chart",
          e["grouped"] and e["count"] == "· 5" and "Cash and income charts" in e["charts"] and "Nothing fetched from SQL yet" in e["charts"]
          and ">Open Books" in e["charts"] and "ch-plot" not in e["charts"], (e["grouped"], e["count"], e["charts"][:600]))
    f = o["CHF"]["charts"]
    check("a US dollar account: why there is no total, and a picker of the accounts",
          "<select" in f and 'value="310-1000" selected' in f and 'value="310-2000"' in f and "together" not in f.split("<select")[1].split("</select>")[0]
          and "different currencies are not added together" in f)
    check("...choosing another redraws, the focus staying on the picker", 'value="310-2000" selected' in o["second"]["html"] and o["second"]["focused"] == [f"ch-acct-{CHF}"], o["second"]["focused"])
    note = "Dollar is a USD account: the figure here"
    check("...the foreign currency note shows only while that account is drawn, by its label",
          "the figure here" not in f and note in o["second"]["html"], (note in f, note in o["second"]["html"]))
    check("a gap in the journal is said", "May 2025. Not drawn: " in o["CHG"]["charts"] and "May be incomplete" in o["CHG"]["charts"] and "months are missing or may be incomplete" in o["CHG"]["charts"])
    check("no opening balance is said, and no balance is drawn", "No opening balance of 310-1000" in o["CHN"]["charts"] and 'class="ch-dot' not in o["CHN"]["charts"])
    check("a bank account with no G/L code is said", "No G/L code is set for Savings" in o["CHC"]["charts"])
    check("figures that don't reconcile to the trial balance say so", "Doesn't reconcile to the trial balance" in o["unreconciled"] and "reconcile" not in b)
    check("arrow keys move between months and Escape hides the figures", o["arrow"] == [-1, 0, True] and o["end"] and o["escape"], (o["arrow"], o["end"], o["escape"]))
    check("a month's figures stay inside the chart's visible width", o["tip"] == [-10, -152, -36], o["tip"])
    w = o["waiting"]
    check("while the charts load, the cards are read, drawn and grouped without them",
          "Loading Cash and income charts" in w["charts"] and "Nothing fetched from SQL yet" in w["pl"] and w["count"] == "· 4" and o["waited"] == "· 5", (w["count"], o["waited"]))
    fl = o["failed"]["charts"]
    check("charts that can't be read say so with Try again, the other cards unaffected",
          "Could not load, try again" in fl and 'data-ov-retry="charts"' in fl and "Could not load" not in o["failed_pl"] and not o["failed"]["grouped"], fl)
    check("...Try again reads the charts alone and moves the focus to them", o["retried"]["asked"] == [f"/api/overview/charts?month={M}&entity_id={CHA}"]
          and ">Cash position</h3>" in o["retried"]["html"] and o["retried"]["focused"] == ["ov-link-charts"], o["retried"]["focused"])
    check("Books has its four tabs and no Charts tab", json.loads(o["books"]) == [["tb", "ledger", "pl", "bs"], {}], o["books"])

css = (Path(__file__).resolve().parents[1] / "static" / "app.css").read_text(encoding="utf-8")
narrow = re.search(r"@media \(max-width: 640px\) \{\s*\.ch-plot[^@]*?\.ch-inner \{ min-width: calc\(var\(--n\) \* (\d+)px\)", css)
check("on a phone twelve months are no wider than the chart (238px at 360px), so the first is not cut off",
      narrow is not None and 12 * int(narrow.group(1)) <= 238, narrow and narrow.group(0))
readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "overview_charts_test" in readme)
shutil.rmtree(tmp, ignore_errors=True)
print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
