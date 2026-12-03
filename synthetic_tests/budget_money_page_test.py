"""The page half of the Budget money fixes of 2026-12-03, on made-up records only. The page script runs in Node on a small
stand-in page (an element per id, no browser), and every request is answered by the real server. It checks:
  - a new bank balance typed while the one kept is for an earlier day is not saved at once: the page asks whether it is as at
    today or as at that day (a correction), says it is not saved yet, and saves it with the day picked (today: the page then
    shows the budget as at today); Cancel sends nothing and puts the kept figure back; a balance kept as at today is saved
    with no question;
  - with a balance kept with its own date, changing the date box sends nothing: the budget is shown as at that day, the
    balance keeps its date and the page says so (Use <date>);
  - the table's TOTAL row says how many lines with an amount are not paid yet instead of Matched while any is, and Matched
    once all are paid;
  - a line whose payment was deleted says it is not counted.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_money_page_test
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-money-page-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8766}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": f"QM{c}", "name": f"Quillmoor Meadow {c} Sdn Bhd", "accounts": [{"label": f"Meadow {c} daily", "bank": "Sample Bank", "number": f"000-74{i}"}]}
    for i, c in enumerate("ABCD")]}), encoding="utf-8")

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


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {e["id"]: e["accounts"][0]["id"] for e in meta["entities"]}
QMA, QMB, QMC, QMD = (IDS[f"QM{c}"] for c in "ABCD")
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"
TODAY = date.today().isoformat()
KEPT = day(1) if day(1) != TODAY else day(2)  # a day before today's, the balance kept as at it


def hand(eid, desc, amount, paid=None):
    return j("post", "/api/payments", json={"entity_id": eid, "month": M, "description": desc, "category": "utility", "amount": amount,
                                            "account_id": ACCT[eid], "due_date": day(20), "paid_date": day(paid) if paid else None})["id"]


FENCE = {}
for eid in (QMA, QMB, QMC, QMD):
    j("post", "/api/months/open", json={"entity_id": eid, "month": M})
    FENCE[eid] = hand(eid, "Meadow fence - sample", 100)
for eid in (QMA, QMB, QMC):
    j("post", "/api/budget/setup", json={"entity_id": eid, "month": M})
    j("post", "/api/budget/header", json={"entity_id": eid, "month": M, "balance": 10000, "as_at": KEPT})
P_PAID = hand(QMD, "Meadow gate - sample", 100, paid=2)
P_GONE = hand(QMD, "Meadow stile - sample", 70)
j("post", "/api/budget/setup", json={"entity_id": QMD, "month": M})
L_GONE = next(x["id"] for x in j("get", f"/api/budget?entity={QMD}&month={M}")["lines"] if x["payment_id"] == P_GONE)
j("delete", f"/api/payments/{P_GONE}")  # its line stays, not counted

PROBE = r"""
const fs = require("fs"), vm = require("vm"), readline = require("readline");
const [appPath, fxPath] = process.argv.slice(2);
const FX = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const waiting = new Map(); let askN = 0;
readline.createInterface({ input: process.stdin }).on("line", l => { const m = JSON.parse(l); const f = waiting.get(m.id); waiting.delete(m.id); f(m); });
const server = (method, path, body) => new Promise(res => { const id = ++askN; waiting.set(id, res); process.stdout.write("@@REQ " + JSON.stringify({ id, method, path, body }) + "\n"); });
// NET.lost: a change whose answer is lost on the way back (it was done). NET.unread: while on, the budget can't be read.
const NET = { sent: [], lost: null, unread: false, busy: 0, asked: 0 };
async function fetch(path, init = {}) {
  const method = init.method || "GET", body = init.body ? JSON.parse(init.body) : null;
  if (method !== "GET") NET.sent.push([method, path, body]);
  NET.busy++;
  try {
    if (NET.unread && method === "GET" && path.startsWith("/api/budget?")) return { ok: false, status: 500, json: async () => ({ error: "test: the budget can't be read" }) };
    const r = await server(method, path, body);
    if (method !== "GET" && NET.lost && NET.lost.test(path)) { NET.lost = null; throw new TypeError("Failed to fetch"); }
    return { ok: r.status < 400, status: r.status, json: async () => r.body };
  } finally { NET.busy--; }
}
const els = {}, docListeners = {}, marks = [], FOCUS = [];  // FOCUS: the ids of the elements the page gave the focus to
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, listeners: {},
  classList: { add() {}, remove() {}, contains() { return false; } }, addEventListener(t, f) { (this.listeners[t] ||= []).push(f); },
  querySelectorAll() { return []; }, querySelector() { return null; }, setAttribute() {}, removeAttribute() {}, focus() { FOCUS.push(id); }, remove() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], getElementById: () => null,
  activeElement: null, addEventListener(t, f) { (docListeners[t] ||= []).push(f); } };
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} }, noteMark: (id, m) => { if (m) marks.push([id, m]); }, noteAsk: () => { NET.asked++; } });
const run = code => vm.runInContext(code, ctx);
const idle = async () => { for (let calm = 0; calm < 4;) { await sleep(15); calm = NET.busy ? 0 : calm + 1; } };
const fire = async (id, type, target, more = {}) => { const all = (el(id).listeners[type] || []).map(f => f({ target, preventDefault() {}, ...more })); await Promise.all(all); await idle(); };
const html = () => el("bud").innerHTML;
const toast = () => el("toast").textContent || "";
const clear = () => { NET.sent.length = 0; marks.length = 0; FOCUS.length = 0; NET.asked = 0; el("toast").textContent = ""; };
const lineBox = (line, f, id, value) => fire("bud", "change", { id, value, dataset: { f }, closest: s => s === "tr[data-line]" ? { dataset: { line: String(line) } } : null });
const press = (ds, id = "") => fire("bud", "click", { id, dataset: ds, closest() { return this; }, isConnected: false });  // the button is no longer on the page by the time its answer is in
const state_ = () => ({ sent: NET.sent.slice(), html: html(), toast: toast(), asked: NET.asked, focus: FOCUS.slice() });
const out = {};
const tryit = async (name, fn) => { try { out[name] = await fn(); } catch (e) { out[name] = { error: String(e && e.stack || e).slice(0, 600) }; } };
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  run("markField = (id, m) => noteMark(id, m)");
  run("ask = async () => { noteAsk(); return true; }");  // a confirmation box, if one were asked for
  await idle();
  const show = async entity => {
    run(`state.view = "budget"; state.entity = ${entity}; state.month = "${FX.month}"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} }; state.asAt = null`);
    el("bud").listeners = {}; el("bud").innerHTML = ""; document.activeElement = null; await run("render()"); await idle(); return html();
  };
  const typeBal = async v => { el("bud-bal").value = v; await fire("bud", "change", { id: "bud-bal", value: v, dataset: {} }); };
  const typeDate = async v => { el("bud-date").value = v; await fire("bud", "change", { id: "bud-date", value: v, dataset: {} }); };
  // a new balance for one kept as at an earlier day: asked, then as at today
  await tryit("ask", async () => { await show(FX.QMA); clear(); await typeBal("2,000"); return state_(); });
  await tryit("today", async () => { clear(); el("bud-ask-today").checked = true; el("bud-ask-saved").checked = false; await press({}, "bud-ask-save"); return state_(); });
  // kept as at today now: no question
  await tryit("again", async () => { clear(); await typeBal("2,500"); return state_(); });
  // a correction of the kept day's figure
  await tryit("askB", async () => { await show(FX.QMB); clear(); await typeBal("3,000"); return state_(); });
  await tryit("saved", async () => { clear(); el("bud-ask-today").checked = false; el("bud-ask-saved").checked = true; await press({}, "bud-ask-save"); return state_(); });
  // Cancel
  await tryit("askC", async () => { await show(FX.QMC); clear(); await typeBal("4,000"); return state_(); });
  await tryit("cancel", async () => { clear(); await press({}, "bud-ask-cancel"); return state_(); });
  // the date alone, with a balance kept with its own date
  await tryit("date", async () => { await show(FX.QMC); clear(); await typeDate(FX.day15); return state_(); });
  // a second figure while asked: the words follow, the page is not drawn again (a Save press then still lands)
  await tryit("reword", async () => { await show(FX.QMB); clear(); await typeBal("3,100"); const was = html(); el("bud-ask-h").textContent = "";
    await typeBal("3,200"); const st = { ...state_(), same: html() === was, words: el("bud-ask-h").textContent }; clear(); await press({}, "bud-ask-cancel"); return st; });
  // the TOTAL row, a removed line
  await tryit("total", async () => ({ html: await show(FX.QMD) }));
  await tryit("allpaid", async () => { await server("PATCH", `/api/payments/${FX.P_FENCE}`, { paid_date: FX.day2 }); return { html: await show(FX.QMD) }; });
  process.stdout.write("@@OUT " + JSON.stringify(out) + "\n");
  process.exit(0);
})().catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

fx = tmp / "fixtures.json"
fx.write_text(json.dumps({"QMA": QMA, "QMB": QMB, "QMC": QMC, "QMD": QMD, "month": M, "day15": day(15), "day2": day(2), "P_FENCE": FENCE[QMD]}), encoding="utf-8")
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
node = shutil.which("node")
o = None
if not node:
    print("SKIPPED the page checks: Node.js isn't installed")
    raise SystemExit(0)
proc = subprocess.Popen([node, str(probe), app_bundle(tmp / "app.js"), str(fx)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, text=True, encoding="utf-8")
errors = []
reader = threading.Thread(target=lambda: errors.append(proc.stderr.read()), daemon=True)
reader.start()
watchdog = threading.Timer(240, proc.kill)
watchdog.start()
after = {}  # the records right after each change the page sent: {(method, path, body json): stored line}
try:
    for line in proc.stdout:
        if line.startswith("@@REQ "):
            req = json.loads(line[6:])
            kw = {"headers": H}
            if req["body"] is not None:
                kw["json"] = req["body"]
            res = client.open(BASE + req["path"], method=req["method"], **kw)
            if req["method"] != "GET":
                after[(req["method"], req["path"], json.dumps(req["body"], sort_keys=True))] = {r["id"]: r for r in q("SELECT * FROM budget_lines")}
            proc.stdin.write(json.dumps({"id": req["id"], "status": res.status_code, "body": res.get_json(silent=True) or {}}) + "\n")
            proc.stdin.flush()
        elif line.startswith("@@OUT "):
            o = json.loads(line[6:])
    proc.wait(timeout=30)
finally:
    watchdog.cancel()
    if proc.poll() is None:
        proc.kill()
reader.join(timeout=5)
check("the page script ran on the stand-in page, against the real server", o is not None, "".join(errors)[-1500:])
o = o or {}
for k, v in o.items():
    if isinstance(v, dict) and v.get("error"):
        print(f"     {k}: {v['error']}")


def get(*keys, default=""):
    v = o
    for k in keys:
        v = v.get(k) if isinstance(v, dict) else None
        if v is None:
            return default
    return v


def words(markup):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", markup or "")).strip()


def sent(*keys):
    return [(m, p, b) for m, p, b in get(*keys, "sent", default=[])]


def header_posts(*keys):
    return [b for m, p, b in sent(*keys) if p == "/api/budget/header"]


def budget_row(eid):
    return q("SELECT balance, as_at FROM budgets WHERE entity_id = ? AND month = ?", (eid, M))[0]


def tot(page):
    m = re.search(r'<tr class="tot">[\s\S]*?</tr>', page or "")
    return words(m[0]) if m else ""


ask = get("ask", "html")
check("a new balance typed while the one kept is for an earlier day is not saved: nothing is sent", header_posts("ask") == [], sent("ask"))
check("...the page asks whether it is as at today or as at the kept day, and says it is not saved yet",
      'id="bud-ask-today"' in ask and 'id="bud-ask-saved"' in ask and "(correcting that day's figure)" in words(ask)
      and "Not saved yet." in words(ask) and "Is RM 2,000.00 as at:" in words(ask), words(re.search(r'<div class="bud-ask"[\s\S]*?Not saved yet', ask or "")[0] if 'bud-ask' in (ask or "") else ""))
check("...the box keeps what was typed while asking", 'id="bud-bal"' in ask and 'value="2,000"' in ask)
check("...the focus goes to the first choice", get("ask", "focus", default=[])[-1:] == ["bud-ask-today"], get("ask", "focus"))
check("Save balance with Today sends the balance as at today", header_posts("today") == [{"entity_id": QMA, "month": M, "balance": 2000, "as_at": TODAY}],
      sent("today"))
check("...the page is read again with it as at today (the records, after the next change, still hold today), the question gone",
      'value="2,000.00"' in get("today", "html") and budget_row(QMA) == {"balance": 2500, "as_at": TODAY} and 'id="bud-ask"' not in get("today", "html")
      and f'id="bud-date" type="date" min="' in get("today", "html") and f'value="{TODAY}"' in get("today", "html"), budget_row(QMA))
check("a balance kept as at today is changed with no question, still as at today",
      header_posts("again") == [{"entity_id": QMA, "month": M, "balance": 2500, "as_at": TODAY}] and 'id="bud-ask"' not in get("again", "html"),
      sent("again"))
check("the correction choice sends the balance as at the kept day", header_posts("saved") == [{"entity_id": QMB, "month": M, "balance": 3000, "as_at": KEPT}]
      and budget_row(QMB) == {"balance": 3000, "as_at": KEPT}, (sent("saved"), budget_row(QMB)))
check("Cancel sends nothing, the question goes and the box shows the kept figure again",
      sent("askC") == [] and sent("cancel") == [] and 'id="bud-ask"' not in get("cancel", "html") and 'value="10,000.00"' in get("cancel", "html")
      and budget_row(QMC) == {"balance": 10000, "as_at": KEPT}, (sent("cancel"), budget_row(QMC)))
check("with a balance kept with its own date, changing the date box sends nothing and the balance keeps its date",
      header_posts("date") == [] and budget_row(QMC) == {"balance": 10000, "as_at": KEPT}, (sent("date"), budget_row(QMC)))
check("...the budget is shown as at that day, and the page says the balance is as at its own day, with Use <date>",
      "The balance you entered is as at" in words(get("date", "html")) and 'data-saved-balance="1"' in get("date", "html"), words(get("date", "html"))[:600])
check("a second figure typed while asked changes the question's words without drawing the page again, and sends nothing",
      get("reword", "same") is True and "RM 3,200.00" in get("reword", "words") and header_posts("reword") == [],
      (get("reword", "same"), get("reword", "words"), sent("reword")))
check("the TOTAL row says how many lines with an amount are not paid yet, not Matched, while any is",
      "1 line not paid yet" in tot(get("total", "html")) and "Matched" not in tot(get("total", "html")), tot(get("total", "html")))
check("...and Matched once every line with an amount is paid", "Matched" in tot(get("allpaid", "html")) and "not paid yet" not in tot(get("allpaid", "html")),
      tot(get("allpaid", "html")))
check("...and the count under Still to pay leaves the removed line out (the fence only)",
      re.search(r'Still to pay after [^<]*</span><b[^>]*>RM 100\.00</b><span class="n">1 payment</span>', get("total", "html") or "") is not None,
      re.findall(r"Still to pay after[\s\S]{0,200}", get("total", "html") or "")[:1])
gone = re.search(rf'<tr data-line="{L_GONE}">[\s\S]*?</tr>', get("total", "html") or "")
check("a line whose payment was deleted says it is not counted, and is not one of the lines not paid yet",
      gone and "Its payment was removed, so this line is not counted." in words(gone[0]) and "Payment removed: not counted" in words(gone[0]),
      words(gone[0]) if gone else "no row")

shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\nbudget_money_page_test: all passed")
