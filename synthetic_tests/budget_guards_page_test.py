"""The page half of the Budget rules and guards of 2026-12-03, on made-up records only. The page script runs in Node on a
small stand-in page (an element per id, no browser), and every request is answered by the real server. It checks:
  - a filed month's budget is shown read only: a banner says when it was filed and links to the Monthly checklist to reopen
    it; the balance and fund requisition boxes and every line box are disabled; nothing selects, adds, deletes or links a
    line, and Delete budget isn't offered; History stays; a balance typed sends nothing, and the date only shows the budget
    as at that day; a filed month with no stored budget offers no Set up budget;
  - Delete budget asks first, naming the lines and the balance that go, sends how many lines the page showed, and the page
    then offers Set up budget again;
  - Set up budget and Add line pressed twice while saving send once;
  - the date box left empty puts the last date back, says a date is needed, and sends nothing.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_guards_page_test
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

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-guards-page-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8767}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": f"QP{c}", "name": f"Quillmoor Pond {c} Sdn Bhd", "accounts": [{"label": f"Pond {c} daily", "bank": "Sample Bank", "number": f"000-77{i}"}]}
    for i, c in enumerate("ABCDE")]}), encoding="utf-8")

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
QPA, QPB, QPC, QPD, QPE = (IDS[f"QP{c}"] for c in "ABCDE")
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"
LABEL = db.month_label(M)


def hand(eid, desc, amount, paid=None):
    return j("post", "/api/payments", json={"entity_id": eid, "month": M, "description": desc, "category": "utility", "amount": amount,
                                            "account_id": ACCT[eid], "due_date": day(20), "paid_date": day(paid) if paid else None})["id"]


for eid in (QPA, QPB, QPC, QPD, QPE):
    j("post", "/api/months/open", json={"entity_id": eid, "month": M})
    hand(eid, "Pond pump - sample", 150)
for eid in (QPA, QPC, QPD):
    j("post", "/api/budget/setup", json={"entity_id": eid, "month": M})
    j("post", "/api/budget/header", json={"entity_id": eid, "month": M, "balance": 8000, "as_at": day(1)})
j("post", "/api/budget/lines", json={"entity_id": QPA, "month": M, "description": "Reed cut - sample", "amount": 40})
hand(QPA, "Lily feed - sample", 25)  # no line: Add to budget, but not in a filed month
for eid in (QPA, QPB):
    j("post", "/api/months/close", json={"entity_id": eid, "month": M, "closed": True})
C_LINES = len(q("SELECT id FROM budget_lines WHERE entity_id = ? AND month = ?", (QPC, M)))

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
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} }, noteMark: (id, m) => { if (m) marks.push([id, m]); }, noteAsk: (m, o) => { NET.asked++; NET.askText = (o && o.title || "") + " | " + m; document.activeElement = null; } });  // the question box takes the focus
const run = code => vm.runInContext(code, ctx);
const idle = async () => { for (let calm = 0; calm < 4;) { await sleep(15); calm = NET.busy ? 0 : calm + 1; } };
const fire = async (id, type, target, more = {}) => { const all = (el(id).listeners[type] || []).map(f => f({ target, preventDefault() {}, ...more })); await Promise.all(all); await idle(); };
const html = () => el("bud").innerHTML;
const toast = () => el("toast").textContent || "";
const clear = () => { NET.sent.length = 0; marks.length = 0; FOCUS.length = 0; NET.asked = 0; el("toast").textContent = ""; };
const lineBox = (line, f, id, value) => fire("bud", "change", { id, value, dataset: { f }, closest: s => s === "tr[data-line]" ? { dataset: { line: String(line) } } : null });
const press = (ds, id = "") => fire("bud", "click", { id, dataset: ds, closest() { return this; }, isConnected: false });  // the button is no longer on the page by the time its answer is in
const state_ = () => ({ sent: NET.sent.slice(), html: html(), toast: toast(), asked: NET.asked, askText: NET.askText || "", focus: FOCUS.slice(), marks: marks.slice() });
const out = {};
const tryit = async (name, fn) => { try { out[name] = await fn(); } catch (e) { out[name] = { error: String(e && e.stack || e).slice(0, 600) }; } };
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  run("markField = (id, m) => noteMark(id, m)");
  run("ask = async (m, o) => { noteAsk(m, o); return globalThis.askYes !== false; }");  // a confirmation box: said yes to, unless askYes is false
  await idle();
  const show = async entity => {
    run(`state.view = "budget"; state.entity = ${entity}; state.month = "${FX.month}"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} }; state.asAt = null`);
    el("bud").listeners = {}; el("bud").innerHTML = ""; document.activeElement = null; await run("render()"); await idle(); return html();
  };
  const typeBal = async v => { el("bud-bal").value = v; await fire("bud", "change", { id: "bud-bal", value: v, dataset: {} }); };
  const typeDate = async v => { el("bud-date").value = v; await fire("bud", "change", { id: "bud-date", value: v, dataset: {} }); };
  // two presses of one button before the first is answered (a double click): the second finds it busy
  const twice = async (ds, id = "") => { const t = { id, dataset: ds, disabled: false, closest() { return this; }, isConnected: false, setAttribute() {}, removeAttribute() {} };
    const go = () => (el("bud").listeners.click || []).map(f => f({ target: t, preventDefault() {} }));
    const all = [...go(), ...go()]; await Promise.all(all); await idle(); };
  // a filed month: read only
  await tryit("filed", async () => { await show(FX.QPA); clear(); await typeBal("7,000"); const st = state_(); clear(); await typeDate(FX.day10); return { ...st, date: state_() }; });
  await tryit("filedNone", async () => ({ html: await show(FX.QPB) }));
  // the date box left empty
  await tryit("empty", async () => { await show(FX.QPD); clear(); const t = { id: "bud-date", value: "", defaultValue: FX.day1, dataset: {} };
    await fire("bud", "change", { ...t }); await fire("bud", "focusout", t); return { ...state_(), value: t.value }; });
  // Add line and Set up budget pressed twice
  await tryit("addTwice", async () => { await show(FX.QPD); clear(); await twice({ add: "MYR" }); return state_(); });
  await tryit("setupTwice", async () => { await show(FX.QPE); clear(); await twice({}, "bud-setup"); return state_(); });
  // Delete budget, then Cancel in its question: nothing sent, and the focus back on the button (the question left it nowhere)
  await tryit("cancel", async () => { await show(FX.QPC); clear(); run("askYes = false");
    const t = { id: "bud-delbudget", dataset: {}, disabled: false, closest() { return this; }, isConnected: true, setAttribute() {}, removeAttribute() {}, focus() { FOCUS.push("bud-delbudget"); } };
    document.activeElement = t; await Promise.all((el("bud").listeners.click || []).map(f => f({ target: t, preventDefault() {} }))); await idle();
    run("askYes = true"); return { ...state_(), disabled: t.disabled }; });
  // Delete budget
  await tryit("delete", async () => { await show(FX.QPC); clear(); await press({}, "bud-delbudget"); await idle(); return state_(); });
  process.stdout.write("@@OUT " + JSON.stringify(out) + "\n");
  process.exit(0);
})().catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

fx = tmp / "fixtures.json"
fx.write_text(json.dumps({"QPA": QPA, "QPB": QPB, "QPC": QPC, "QPD": QPD, "QPE": QPE, "month": M, "day1": day(1), "day10": day(10)}), encoding="utf-8")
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




def posts(*keys, path=None):
    return [(p, b) for m, p, b in sent(*keys) if m != "GET" and (path is None or p == path)]


filed = get("filed", "html")
check("a filed month's budget says when it was filed, and links to the Monthly checklist to reopen it",
      'id="bud-filed"' in filed and f"{LABEL} was filed on" in words(filed) and "read-only until the month is reopened" in words(filed)
      and "/payments/checklist" in filed and "Open the Monthly checklist to reopen" in words(filed), words(filed)[:500])
check("...the balance and fund requisition boxes are disabled",
      all(re.search(rf'id="{b}"[^>]*\bdisabled\b', filed) for b in ("bud-bal", "bud-pct", "bud-reqfig")),
      [re.search(rf'<input id="{b}"[^>]*>', filed)[0] if re.search(rf'<input id="{b}"[^>]*>', filed) else b for b in ("bud-bal", "bud-pct", "bud-reqfig")])
boxes = re.findall(r'<(?:input|select) class="cell[^>]*>', filed)
check("...every line box is disabled", boxes and all(re.search(r"\bdisabled\b", b) for b in boxes), [b for b in boxes if "disabled" not in b][:3])
check("...nothing selects, adds, deletes or links a line, and Delete budget isn't offered",
      not any(x in filed for x in ('data-sel="', 'id="bud-all"', 'id="bud-delsel"', 'data-add="', 'data-del="', 'data-add-payment="',
                                   'data-bud-link="', 'data-clear-carried="', 'id="bud-delbudget"')), words(filed)[:300])
check("...each line keeps its History", "data-hist-open=" in filed)
check("...a balance typed sends nothing", posts("filed") == [], posts("filed"))
check("...and a date picked only shows the budget as at that day", posts("filed", "date") == [] and "The month is filed: changing the date only shows" in words(get("filed", "date", "html")),
      posts("filed", "date"))
none = get("filedNone", "html")
check("a filed month with no stored budget offers no Set up budget, and says why",
      'id="bud-setup"' not in none and "can be set up only once it is reopened" in words(none), words(none)[:400])
check("the date box left empty gets the last date back, says a date is needed, and sends nothing",
      get("empty", "value") == day(1) and ["bud-date", "A date is needed, so the last one was put back."] in get("empty", "marks", default=[])
      and posts("empty") == [], (get("empty", "value"), get("empty", "marks"), posts("empty")))
check("Add line pressed twice while saving adds one line", len(posts("addTwice", path="/api/budget/lines")) == 1, posts("addTwice"))
check("Set up budget pressed twice while saving sends once, with no refusal shown",
      len(posts("setupTwice", path="/api/budget/setup")) == 1 and "already set up" not in get("setupTwice", "toast"), (posts("setupTwice"), get("setupTwice", "toast")))
check("Cancel in Delete budget's question sends nothing, and gives the focus back to the button, enabled again",
      get("cancel", "asked") == 1 and posts("cancel") == [] and get("cancel", "focus", default=[])[-1:] == ["bud-delbudget"] and get("cancel", "disabled") is False,
      (posts("cancel"), get("cancel", "focus"), get("cancel", "disabled")))
check("Delete budget asks first, naming the lines and the balance that go",
      get("delete", "asked") == 1 and f"Delete {LABEL}'s budget?" in get("delete", "askText")
      and ("Its line," if C_LINES == 1 else f"Its {C_LINES} lines,") in get("delete", "askText") and "RM 8,000.00" in get("delete", "askText"), get("delete", "askText"))
check("...sends how many lines the page showed", posts("delete", path="/api/budget/delete") == [("/api/budget/delete", {"entity_id": QPC, "month": M, "lines": C_LINES})],
      posts("delete"))
check("...and the page then offers Set up budget again, with the budget gone", 'id="bud-setup"' in get("delete", "html")
      and not q("SELECT 1 FROM budgets WHERE entity_id = ? AND month = ?", (QPC, M)) and "Budget deleted" in get("delete", "toast"), get("delete", "toast"))

shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\nbudget_guards_page_test: all passed")
