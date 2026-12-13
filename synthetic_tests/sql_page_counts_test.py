r"""The SQL page says how many entries it shows of how many, and its search finds older ones (review R10), made-up only.

The page was sent only the newest 300 entries linked to payments and 200 journals and invoices, never said so, and its
search (on the page) couldn't find older ones. Now:
1. /api/sql/entries sends the totals with the newest 300 and 200; show_linked and show_docs ask for more (Show more).
2. /api/sql/entries/find searches every linked entry on the server, by the same words the page's search uses (doc no.,
   description, amount, payment's description and month), and gives what it found with how many.
3. The page says "Showing the newest 300 of 320 linked entries" and "Showing the newest 200 of 230 journals and
   invoices", each with Show more; the entries count is of all 320 linked. A search typed asks the server and lists the
   old voucher it found; Show more reads the page again with more.
4. A search of the server that fails (review R10 follow-up) leaves neither the count nor the Linked fold saying it is
   searching: both say the older linked entries couldn't be searched, and typing the search again asks again.

Run: .venv\Scripts\python -m synthetic_tests.sql_page_counts_test
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-sql-counts-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXC", "name": "Example Counts Sdn Bhd", "uses_sql": True, "accounts": [{"label": "Ops", "bank": "Example Bank", "number": "000-555"}]},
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


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
EID = q("SELECT id FROM entities WHERE code = 'EXC'")[0]["id"]
AID = q("SELECT id FROM accounts WHERE entity_id = ?", (EID,))[0]["id"]


def j(path, expect=200):
    r = c.get(BASE + path, headers=H)
    assert r.status_code == expect, (path, r.status_code, r.data[:400])
    return r.get_json()


# ---------- 320 made-up vouchers linked to payments, 230 journals not linked ----------
con = db.connect()
con.arm("user", "test: made-up SQL entries")
con.execute("UPDATE entities SET first_month = '2025-01' WHERE id = ?", (EID,))
imp = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'made-up.csv', ?, 550, 320)",
                  (EID, db.now())).lastrowid
for i in range(320):
    day = f"2025-{1 + i // 30:02d}-{1 + i % 28:02d}"
    desc = "Quokka lantern repair" if i == 0 else f"Made-up supply {i:04d}"
    pid = con.execute("""INSERT INTO payments (entity_id, month, account_id, category, description, amount, due_date, paid_date, direction,
                         created_at) VALUES (?, ?, ?, 'other', ?, ?, ?, ?, 'out', ?)""",
                      (EID, day[:7], AID, desc, 100 + i, day, day, db.now())).lastrowid
    con.execute("""INSERT INTO sql_entries (import_id, entity_id, doc_no, doc_date, description, amount, direction, doc_type, kind, payment_id, status)
                   VALUES (?, ?, ?, ?, ?, ?, 'out', 'PV', 'payment', ?, 'linked')""", (imp, EID, f"PV-{i:04d}", day, desc.upper(), 100 + i, pid))
for i in range(230):
    day = f"2025-{1 + i // 20:02d}-{1 + i % 28:02d}"
    con.execute("""INSERT INTO sql_entries (import_id, entity_id, doc_no, doc_date, description, amount, doc_type, kind, status)
                   VALUES (?, ?, ?, ?, ?, ?, 'JV', 'journal', 'unlinked')""", (imp, EID, f"JV-{i:04d}", day, f"MADE-UP ACCRUAL {i:04d}", 10 + i))
con.commit()
con.close()

# ---------- 1. the totals, and more on asking ----------
d = j(f"/api/sql/entries?entity={EID}")
check("the newest 300 linked entries are sent, with the total of 320", len(d["linked"]) == 300 and d.get("totals", {}).get("linked") == 320,
      (len(d["linked"]), d.get("totals")))
check("the newest 200 journals and invoices are sent, with the total of 230", len(d["documents"]) == 200 and d["totals"]["documents"] == 230,
      (len(d["documents"]), d["totals"]))
check("the oldest voucher isn't among those sent", "PV-0000" not in {x["doc_no"] for x in d["linked"]})
more = j(f"/api/sql/entries?entity={EID}&show_linked=600&show_docs=400")
check("Show more asks for more and gets them all", len(more["linked"]) == 320 and len(more["documents"]) == 230)
check("a nonsense count is the default", len(j(f"/api/sql/entries?entity={EID}&show_linked=abc")["linked"]) == 300)

# ---------- 2. the search on the server ----------
f = j(f"/api/sql/entries/find?entity={EID}&q=quokka")
check("the server's search finds the oldest voucher by its words", [x["doc_no"] for x in f["linked"]] == ["PV-0000"] and f["found"] == 1, f)
check("by its number and its payment's month too", [x["doc_no"] for x in j(f"/api/sql/entries/find?entity={EID}&q=pv-0000%20january%202025")["linked"]] == ["PV-0000"])
check("by its number and amount", [x["doc_no"] for x in j(f"/api/sql/entries/find?entity={EID}&q=PV-0001%20101.00")["linked"]] == ["PV-0001"])
wide = j(f"/api/sql/entries/find?entity={EID}&q=made-up")
check("a wide search says how many it found, listing at most 300", wide["found"] == 319 and len(wide["linked"]) == 300, (wide["found"], len(wide["linked"])))
check("an empty search finds nothing", j(f"/api/sql/entries/find?entity={EID}&q=")["found"] == 0)

# ---------- 3. the page ----------
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, docListeners = {}, asked = [];
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, listeners: {}, files: [],
  classList: { add() {}, remove() {}, contains() { return false; }, toggle() {} }, addEventListener(t, f) { (this.listeners[t] ||= []).push(f); },
  querySelectorAll() { return []; }, querySelector() { return null; }, setAttribute(k, v) { this["@" + k] = v; }, removeAttribute(k) { delete this["@" + k]; },
  focus() {}, remove() {}, scrollIntoView() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], getElementById: () => null,
  addEventListener(t, f) { (docListeners[t] ||= []).push(f); } };
async function fetch(path, init = {}) {
  asked.push(path);
  let r = fx.routes[path];
  if (r === undefined && path.startsWith("/api/audit/status")) r = { ok: true };
  if (r === undefined) return { ok: false, status: 404, json: async () => ({ error: "not stubbed: " + path }) };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(r)) };
}
const ctx = vm.createContext({ document, fetch, FormData: class { append() {} }, console, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} } });
const run = code => vm.runInContext(code, ctx);
const pause = ms => new Promise(r => setTimeout(r, ms || 30));
const target = (dataset = {}, id = "", more = {}) => ({ id, dataset, closest() { return this; }, getAttribute(k) { return this["@" + k] ?? null; }, setAttribute() {},
  removeAttribute() {}, classList: { toggle() {}, add() {}, remove() {}, contains() { return false; } }, querySelector() { return null; }, querySelectorAll() { return []; }, ...more });
const fire = async (type, ev) => { for (const f of docListeners[type] || []) await f({ preventDefault() {}, stopPropagation() {}, ...ev }); await pause(); };
const out = {};
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await pause();
  run(`state.view = "sql"; state.entity = ${fx.eid}; render.company = ${fx.eid}; state.month = "2026-10"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} }; state.sq = null;`);
  await run("render()"); await pause();
  out.page = el("main").innerHTML; out.count0 = el("sq-count").textContent;
  run('state.sqlOpen.linked = true; sqPaint("entries")'); out.linkedOpen = el("sqlEntries").innerHTML;
  await fire("input", { target: target({ search: "sql" }, "", { value: "quokka" }) });
  out.typing = el("sq-count").textContent;
  await pause(400);
  out.found = el("sqlEntries").innerHTML; out.foundCount = el("sq-count").textContent;
  await fire("input", { target: target({ search: "sql" }, "", { value: "wombat" }) });  // its search fails (not stubbed: 404)
  await pause(400);
  out.failCount = el("sq-count").textContent; out.failFold = el("sqlEntries").innerHTML;
  await fire("input", { target: target({ search: "sql" }, "", { value: "wombat" }) });
  await pause(400);
  out.failAsked = asked.filter(p => p.includes("q=wombat")).length;
  await fire("input", { target: target({ search: "sql" }, "", { value: "" }) });
  await fire("click", { target: target({ sqMore: "linked" }, "sq-more-linked") }); await pause(100);
  out.afterMore = el("main").innerHTML; out.asked = asked;
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
fx = tmp / "fixture.json"
fx.write_text(json.dumps({"eid": EID, "routes": {
    "/api/meta": j("/api/meta"), f"/api/sql/entries?entity={EID}": d, f"/api/sql/entries?entity={EID}&show_linked=600": more,
    f"/api/sql/entries/find?entity={EID}&q=quokka": f}}), encoding="utf-8")
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
node = shutil.which("node")
check("Node.js is there to run the page", node is not None)
r = subprocess.run([node, str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True, encoding="utf-8", timeout=120)
check("the page script ran", r.returncode == 0 and r.stdout.strip(), r.stderr[-1500:])
o = json.loads(r.stdout)
P = o["page"]
check("the page says it shows the newest 200 of 230 journals and invoices, with Show more",
      "Showing the newest 200 of 230 journals and invoices." in P and 'data-sq-more="docs">Show 30 more</button>' in P)
check("Linked to payments counts all 320", "Linked to payments</span><span class=\"muted\">· 320</span>" in P, P[P.find("Linked to payments"):][:200])
check("the entries count is of all of them", o["count0"] == "550 SQL entries", o["count0"])
check("opened, the linked list says it shows the newest 300 of 320 and that the search finds the older ones, with Show more",
      "Showing the newest 300 of 320 linked entries. The search above finds the older ones too." in o["linkedOpen"]
      and 'data-sq-more="linked">Show 20 more</button>' in o["linkedOpen"])
check("while the search is asked of the server, the count says so", "searching the older linked entries" in o["typing"], o["typing"])
check("the search typed asks the server", f"/api/sql/entries/find?entity={EID}&q=quokka" in o["asked"], o["asked"])
check("and lists the old voucher it found", "PV-0000" in o["found"] and "QUOKKA LANTERN REPAIR" in o["found"], o["found"][-600:])
check("the count says how many show of all", o["foundCount"] == "Showing 1 of 550 SQL entries", o["foundCount"])
check("a search of the server that failed: the count says so, and no longer says searching",
      "couldn't search the older linked entries" in o["failCount"] and "searching" not in o["failCount"], o["failCount"])
check("...and the Linked fold says so too, not Searching", "the older ones couldn&#39;t be searched" in o["failFold"]
      and "Searching the older linked entries" not in o["failFold"], o["failFold"][-600:])
check("...and typing the search again asks the server again", o["failAsked"] == 2, o["failAsked"])
check("Show more reads the page again with more linked entries", f"/api/sql/entries?entity={EID}&show_linked=600" in o["asked"]
      and "Showing the newest 300 of 320" not in o["afterMore"], o["asked"])
print("All checks passed.")
