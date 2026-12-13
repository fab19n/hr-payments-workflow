"""A company loaded from the starting data file gets the starter checklist, and an empty checklist offers it (review
R27), on made-up records only.

Only the companies the code had a checklist for got one from seed.json; any other company loaded from it started with
none, and the empty Monthly checklist offered no way to the starter list. Now:
1. each company in seed.json whose code the code has no checklist for starts with the starter checklist, as a company
   added in Setup does (a company not kept in SQL Account without the items asking for SQL vouchers), not built in;
2. its months set up have the checklist (the Overview's Monthly checklist card has items);
3. an empty checklist is offered "Use the starter checklist" (the page script run in Node on the route's real reply),
   and the button sends action starter from the earliest month not filed;
4. the server gives the starter checklist to an empty checklist, bringing the months already set up into line, and
   refuses it for a company that already has a checklist.

Run: .venv\\Scripts\\python -m synthetic_tests.seed_starter_checklist_test
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-seed-starter-checklist-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8776}), encoding="utf-8")  # never the live app's port

from hrp import checklistbook, config, db, rules  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "ZQL", "name": "Zelquarry Lantern Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-611"}]},
    {"code": "QXH", "name": "Quaxholt Kept Here Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-612"}]},
]}), encoding="utf-8")
assert not {"ZQL", "QXH"} & set(rules.CHECKLIST), "made-up codes must not be ones the code has a checklist for"

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:1200].encode("ascii", "backslashreplace").decode())


def run(sql, args=()):
    con = db.connect()
    con.arm("user", "test: made-up records")
    con.execute(sql, args)
    con.commit()
    con.close()


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def call(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:600])
    return r.get_json()


ids = {e["code"]: e["id"] for e in call("get", "/api/meta")["entities"]}
con = db.connect()
want_sql = [c for c, *_ in checklistbook.starter_items(con, 1)]
want_here = [c for c, *_ in checklistbook.starter_items(con, 0)]
con.close()
for code, want in (("ZQL", want_sql), ("QXH", want_here)):
    v = call("get", f"/api/setup/checklist?entity={ids[code]}")
    got = [it["code"] for it in v["items"]]
    check(f"1. {code} from seed.json starts with the starter checklist", got == want, (got, want))
    check("...none of it built in", v["items"] and not any(it["system"] for it in v["items"]), [it["system"] for it in v["items"]])
check("...a company not kept in SQL Account goes without the SQL items", not set(rules.STARTER_SQL_ONLY) & set(want_here) and set(rules.STARTER_SQL_ONLY) <= set(want_sql))

M = db.current_cycle()
call("post", "/api/months/open", json={"entity_id": ids["ZQL"], "month": M})
tasks = call("get", f"/api/month?entity={ids['ZQL']}&month={M}")["tasks"]
check("2. its month set up has the checklist", len(tasks) == len(want_sql), len(tasks))

# ---------- an empty checklist ----------
eid = ids["QXH"]
call("post", "/api/months/open", json={"entity_id": eid, "month": M})
run("DELETE FROM tasks WHERE entity_id = ?", (eid,))
run("DELETE FROM checklist_terms WHERE item_id IN (SELECT id FROM checklist_items WHERE entity_id = ?)", (eid,))
run("DELETE FROM checklist_items WHERE entity_id = ?", (eid,))
empty = call("get", f"/api/setup/checklist?entity={eid}")
check("(the made-up company's checklist is emptied, its month too)", empty["items"] == [] and call("get", f"/api/month?entity={eid}&month={M}")["tasks"] == [])

fx = tmp / "fixture.json"
fx.write_text(json.dumps({"eid": eid, "view": empty}), encoding="utf-8")
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, posts = [];
const el = id => els[id] ||= { id, innerHTML: "", value: "", textContent: "", dataset: {}, isConnected: true, classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
  setAttribute() {}, getAttribute() { return null; }, removeAttribute() {}, focus() {}, contains() { return false; }, querySelectorAll() { return []; }, querySelector() { return null; }, addEventListener() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], addEventListener() {}, activeElement: null, getElementById: id => els[id] || null };
async function fetch(path, init = {}) {
  if (init.method && init.method !== "GET") { posts.push([path, JSON.parse(init.body)]); return { ok: true, status: 200, json: async () => ({ lines: [], item_id: null, affected: { tasks: 12 } }) }; }
  if (path.startsWith("/api/setup/checklist?")) return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(fx.view)) };
  return { ok: false, status: 404, json: async () => ({ error: "not stubbed: " + path }) };
}
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, Date,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: {} });
const run = code => vm.runInContext(code, ctx);
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await new Promise(r => setTimeout(r, 50));
  run(`state.meta = { entities: [{ id: ${fx.eid}, code: "QXH", name: "Quaxholt Kept Here Sdn Bhd", active: 1 }], doc_types: {}, payment_types: {} }; state.entity = ${fx.eid}; state.setup.kind = "checklist"; afterSaved = async () => true;`);
  const box = el("setupBox");
  await run("setupChecklist")(box);
  const html = box.innerHTML;
  await run("chkStarter")({ disabled: false, isConnected: true });
  process.stdout.write(JSON.stringify({ html, posts }));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
node = shutil.which("node")
check("Node.js is there to run the page", node is not None)
res = subprocess.run([node, str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True, encoding="utf-8", timeout=120)
o = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
check("the page script ran", o is not None, res.stderr[-1200:])
sent = None
if o:
    check("3. an empty checklist offers Use the starter checklist", 'data-chk-starter="1"' in o["html"] and "Use the starter checklist</button>" in o["html"], o["html"][-1500:])
    sent = o["posts"][0][1] if o["posts"] else None
    check("...the button sends action starter from the earliest month not filed", sent == {"action": "starter", "entity_id": eid, "from_month": empty["default_from"]}, o["posts"])

body = sent or {"action": "starter", "entity_id": eid, "from_month": empty["default_from"]}
r = call("post", "/api/setup/checklist", json=body)
got = [it["code"] for it in call("get", f"/api/setup/checklist?entity={eid}")["items"]]
check("4. the server gives the empty checklist the starter checklist", got == want_here, got)
check("...and brings the month already set up into line", len(call("get", f"/api/month?entity={eid}&month={M}")["tasks"]) == len(want_here)
      and r["affected"]["tasks"] == len(want_here), r)
again = call("post", "/api/setup/checklist", expect=409, json=body)
check("...and refuses it for a company that already has a checklist", "already has a checklist" in again.get("error", ""), again)

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "seed_starter_checklist_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
