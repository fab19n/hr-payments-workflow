"""The Budget and Recurring screen fixes of review batch 6 (R46 to R50), on made-up records only. The page script runs in Node
on a small stand-in page (an element per id, no browser), and every request is answered by the real server. It checks:
  - R46: in a filed month, Recurring shows "Filed" with a link to reopen it on the Monthly checklist on a row not in the
    month, instead of an Add to <month> button the server would refuse; an open month keeps Add to <month>;
  - R47: each budget line's cells carry their place in a small block (Select, number, History and Delete line on its top
    row), with the block's own words; the stylesheet lays the lines out as blocks, on screen only, where the section is
    narrower than the table (a 1280 px laptop with the side menu open), and keeps the table where it fits and in print;
  - R48: the list of the month's payments with no line is headed "Payments not in the budget";
  - R49: the Still to pay card counts lines ("N lines"), those with no amount among them, and says how many have none;
  - R50: Delete line, alone or for the lines selected, names a line with no amount as "no amount set", never RM 0.00.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_screens_test
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-screens-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8793}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import STATIC, app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": f"QV{c}", "name": f"Quillmoor Vale {c} Sdn Bhd", "accounts": [{"label": f"Vale {c} daily", "bank": "Sample Bank", "number": f"000-81{i}"}]}
    for i, c in enumerate("ABC")]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900].encode("ascii", "backslashreplace").decode())


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def j(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:600])
    return r.get_json()


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {e["id"]: e["accounts"][0]["id"] for e in meta["entities"]}
QVA, QVB, QVC = IDS["QVA"], IDS["QVB"], IDS["QVC"]
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"  # noqa: E731
MON = db.month_label(M).split(" ")[0][:3]


def hand(eid, desc, amount, paid=None):
    return j("post", "/api/payments", json={"entity_id": eid, "month": M, "description": desc, "category": "utility", "amount": amount,
                                            "account_id": ACCT[eid], "due_date": day(20), "paid_date": day(paid) if paid else None})["id"]


# The budget: a line linked to its payment, a typed line, a line with no amount, and a payment with no line.
j("post", "/api/months/open", json={"entity_id": QVA, "month": M})
hand(QVA, "Pond pump - sample", 150)
j("post", "/api/budget/setup", json={"entity_id": QVA, "month": M})
j("post", "/api/budget/header", json={"entity_id": QVA, "month": M, "balance": 8000, "as_at": day(1)})
j("post", "/api/budget/lines", json={"entity_id": QVA, "month": M, "description": "Reed cut - sample", "amount": 40})
j("post", "/api/budget/lines", json={"entity_id": QVA, "month": M, "description": "Gravel - sample"})
hand(QVA, "Lily feed - sample", 25)
LINES = {x["description"]: x for x in j("get", f"/api/budget?entity={QVA}&month={M}")["lines"]}
BLANK = LINES["Gravel - sample"]["id"]
check("the made-up budget has a line with no amount", LINES["Gravel - sample"]["amount"] is None, LINES)

# Recurring: a stopped recurring payment is never added to a month, so its row offers Add to <month> while the month is open.
for eid in (QVB, QVC):
    pid = j("post", "/api/payees", json={"entity_id": eid, "name": "Old storage - sample", "category": "rental", "amount": 150, "due_day": 1,
                                         "account_id": ACCT[eid]})["id"]
    j("post", f"/api/payees/{pid}/stop", json={"reason": "No longer used (sample)"})
    j("post", "/api/months/open", json={"entity_id": eid, "month": M})
j("post", "/api/months/close", json={"entity_id": QVC, "month": M, "closed": True})

PROBE = r"""
const fs = require("fs"), vm = require("vm"), readline = require("readline");
const [appPath, fxPath] = process.argv.slice(2);
const FX = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const waiting = new Map(); let askN = 0;
readline.createInterface({ input: process.stdin }).on("line", l => { const m = JSON.parse(l); const f = waiting.get(m.id); waiting.delete(m.id); f(m); });
const server = (method, path, body) => new Promise(res => { const id = ++askN; waiting.set(id, res); process.stdout.write("@@REQ " + JSON.stringify({ id, method, path, body }) + "\n"); });
const NET = { sent: [], busy: 0, asked: 0, askText: "", askList: [] };
async function fetch(path, init = {}) {
  const method = init.method || "GET", body = init.body ? JSON.parse(init.body) : null;
  if (method !== "GET") NET.sent.push([method, path, body]);
  NET.busy++;
  try { const r = await server(method, path, body); return { ok: r.status < 400, status: r.status, json: async () => r.body }; }
  finally { NET.busy--; }
}
const els = {}, docListeners = {};
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, listeners: {},
  classList: { add() {}, remove() {}, contains() { return false; } }, addEventListener(t, f) { (this.listeners[t] ||= []).push(f); },
  querySelectorAll() { return []; }, querySelector() { return null; }, setAttribute() {}, removeAttribute() {}, focus() {}, remove() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], getElementById: () => null,
  activeElement: null, addEventListener(t, f) { (docListeners[t] ||= []).push(f); } };
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} },
  noteAsk: (m, o) => { NET.asked++; NET.askText = (o && o.title || "") + " | " + m; NET.askList = ((o && o.list) || []).map(x => x.text); } });
const run = code => vm.runInContext(code, ctx);
const idle = async () => { for (let calm = 0; calm < 4;) { await sleep(15); calm = NET.busy ? 0 : calm + 1; } };
const fire = async (id, type, target) => { await Promise.all((el(id).listeners[type] || []).map(f => f({ target, preventDefault() {} }))); await idle(); };
const press = (ds, id = "") => fire("bud", "click", { id, dataset: ds, closest() { return this; }, isConnected: false });
const out = {};
const tryit = async (name, fn) => { try { out[name] = await fn(); } catch (e) { out[name] = { error: String(e && e.stack || e).slice(0, 600) }; } };
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  run("ask = async (m, o) => { noteAsk(m, o); return false; }");  // every question is answered Cancel: nothing is deleted
  await idle();
  const show = async (view, entity, box) => {
    run(`state.view = "${view}"; state.entity = ${entity}; state.month = "${FX.month}"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} }; state.asAt = null`);
    el(box).listeners = {}; el(box).innerHTML = ""; await run("render()"); await idle(); return el(box).innerHTML;
  };
  await tryit("budget", async () => ({ html: await show("budget", FX.QVA, "bud") }));
  await tryit("delOne", async () => { NET.sent.length = 0; await press({ del: String(FX.blank) }); return { askText: NET.askText, list: NET.askList, sent: NET.sent.slice() }; });
  await tryit("delSel", async () => { NET.sent.length = 0; run(`BUD.sel.clear(); for (const x of BUD.visible) BUD.sel.add(x)`);
    await press({}, "bud-delsel"); return { askText: NET.askText, list: NET.askList, sent: NET.sent.slice() }; });
  await tryit("recOpen", async () => ({ html: await show("payees", FX.QVB, "main") }));
  await tryit("recFiled", async () => ({ html: await show("payees", FX.QVC, "main") }));
  process.stdout.write("@@OUT " + JSON.stringify(out) + "\n");
  process.exit(0);
})().catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

fx = tmp / "fixtures.json"
fx.write_text(json.dumps({"QVA": QVA, "QVB": QVB, "QVC": QVC, "month": M, "blank": BLANK}), encoding="utf-8")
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
try:
    for line in proc.stdout:
        if line.startswith("@@REQ "):
            req = json.loads(line[6:])
            kw = {"headers": H}
            if req["body"] is not None:
                kw["json"] = req["body"]
            res = client.open(BASE + req["path"], method=req["method"], **kw)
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


# ---------- R46: Recurring in a filed month ----------
rec_open, rec_filed = get("recOpen", "html"), get("recFiled", "html")
check("R46: an open month's row not in the month offers Add to <month>", "data-add-month=" in rec_open and f"Add to {MON}" in words(rec_open),
      words(rec_open)[-600:])
check("R46: a filed month's row offers no Add to <month>", "data-add-month=" not in rec_filed and f"Add to {MON}" not in words(rec_filed),
      words(rec_filed)[-600:])
filed_cell = re.search(r'<span class="muted small rc-filed">[\s\S]*?</span>', rec_filed)
check("R46: ...it says Filed, with a link to reopen the month on the Monthly checklist",
      bool(filed_cell) and words(filed_cell[0]).startswith("Filed") and "reopen on the Monthly checklist" in words(filed_cell[0])
      and re.search(r'href="#/QVC/' + M + r'/payments/checklist"', filed_cell[0]), filed_cell[0] if filed_cell else words(rec_filed)[-600:])

# ---------- R47: the budget lines as blocks where the table doesn't fit ----------
bud = get("budget", "html")
line_rows = re.findall(r'<tr data-line="\d+">[\s\S]*?</tr>', bud)
need = ["bl-c-sel", "bl-c-no", "bl-c-d", "bl-c-k", "bl-c-a", "bl-c-p", "bl-c-pay", "bl-c-x"]
check("R47: each budget line's cells name their place in the block", line_rows and all(all(f'{c}"' in r or f"{c} " in r for c in need) for r in line_rows),
      [c for c in need if line_rows and c not in line_rows[0]])
check("R47: ...with the block's own words, hidden from screen readers (the boxes have their names)",
      line_rows and all(f'<span class="bl-lab" aria-hidden="true">{t}</span>' in line_rows[0] for t in ("Line", "Description", "Bank / details", "RM budget", "Paid · against budget", "Payment · date")),
      line_rows[0][:800] if line_rows else bud[:400])
x_cell = re.search(r'<td class="noprint bl-c-x">[\s\S]*?</td>', line_rows[0]) if line_rows else None
check("R47: ...History and Delete line sit together in the cell at the block's top", bool(x_cell) and "data-hist-open=" in x_cell[0] and "data-del=" in x_cell[0],
      x_cell[0] if x_cell else "")
noline = re.search(r'<tr class="bud-noline"[\s\S]*?</tr>', bud)
check("R47: a payment with no line is laid out the same way", bool(noline) and all(c in noline[0] for c in ("bl-c-d", "bl-c-a", "bl-c-x")), noline[0][:400] if noline else "")
css = (STATIC / "app.css").read_text(encoding="utf-8")
block = re.search(r"@media screen \{\s*@container budl \(max-width: (\d+)px\) \{([\s\S]*?)\n  \}", css)
table_min = re.search(r"\.bud-tbl \{ min-width: (\d+)px;", css)
check("R47: the stylesheet makes the lines' section a container, and lays a line out as a block below the table's width, on screen only",
      ".bud-cur { container: budl / inline-size; }" in css and block and table_min and int(block[1]) == int(table_min[1]) - 1
      and ".bud-tbl { min-width: 0; }" in block[2] and "grid-template-areas" in block[2] and ".bud-tbl td.bl-c-x { grid-area: top; justify-self: end; }" in block[2],
      (block[1] if block else None, table_min[1] if table_min else None))
side = re.search(r"body \{ display: grid; grid-template-columns: (\d+)px", css)
pad = re.search(r"\nmain \{ max-width: \d+px; padding: \d+px (\d+)px", css)
check("R47: a 1280 px window with the side menu open is narrower than the table, so it gets the blocks, not a sideways scroll",
      side and pad and 1280 - int(side[1]) - 2 * int(pad[1]) <= int(block[1]) if block else False, (side and side[1], pad and pad[1]))
check("R47: the phone note no longer says the table scrolls sideways", "The table scrolls sideways here" not in bud and "each line is shown as a block" in bud)

# ---------- R48 ----------
check("R48: the payments with no line are headed Payments not in the budget, everywhere on the page",
      '<h2 id="bud-nib-h">Payments not in the budget</h2>' in bud and "Paid but not in the budget" not in bud, words(bud)[-500:])

# ---------- R49 ----------
card = re.search(r'id="bud-total">[\s\S]*?<span class="n">([\s\S]*?)</span>', bud)
check("R49: the Still to pay card counts lines, the one with no amount among them, and says so",
      bool(card) and card[1] == "4 lines, 1 with no amount", card[1] if card else words(bud)[:600])

# ---------- R50 ----------
check("R50: Delete line names a line with no amount as no amount set, never RM 0.00",
      get("delOne", "list", default=[]) == ["Gravel - sample · no amount set"] and get("delOne", "sent", default=[]) == [], (get("delOne", "list"), get("delOne", "sent")))
sel = get("delSel", "list", default=[])
check("R50: ...and so does Delete selected, while a line with an amount keeps it",
      "Gravel - sample · no amount set" in sel and "Reed cut - sample · RM 40.00" in sel and not any("RM 0.00" in x for x in sel), sel)

shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\nbudget_screens_test: all passed")
