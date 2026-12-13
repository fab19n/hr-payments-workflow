"""The side menu's numbers and the bell's are read again straight after a change is saved (review R25), on made-up
records only.

The side menu's numbers (the Next up rows of every company) were read again only on a minute's timer or when a page that
reads Next up was drawn, and the bell's number only when a later page was drawn; after a payment was paid or removed on a
page that doesn't read Next up, the badges kept the old count for up to a minute. Now any change saved (api(): a request
that isn't a GET) reads both again straight after it. The page script runs in Node, on the real routes' replies before
and after a payment is removed:
1. a change saved reads Next up and the bell's number again within a moment, with no page drawn, and the menu's numbers
   follow (one to do fewer);
2. several saves close together are read once;
3. a read (GET) reads nothing again, nor does marking notifications read (the bell counts those itself);
4. a forced read asked while one is out reads again once it is back (it may have been asked before the change).

Run: .venv\\Scripts\\python -m synthetic_tests.menu_after_save_test
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-menu-after-save-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8774}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QMS", "name": "Quillmarsh Saddlery Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-922"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:1200].encode("ascii", "backslashreplace").decode())


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def j(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == 200, (method, path, r.status_code, r.data[:600])
    return r.get_json()


EID = j("get", "/api/meta")["entities"][0]["id"]
M = db.shift_month(db.current_cycle(), -1)
j("post", "/api/months/open", json={"entity_id": EID, "month": M})
pids = [j("post", "/api/payments", json={"entity_id": EID, "month": M, "description": f"Made-up saddle repair {i}", "category": "other",
                                          "direction": "out", "due_date": f"{M}-0{i}", "amount": 100 + i})["id"] for i in (1, 2)]
before = j("get", "/api/next")
for pid in pids:
    j("delete", f"/api/payments/{pid}")
after = j("get", "/api/next")
check("(removing the payments not in SQL takes a row off Next up)", len(after["items"]) == len(before["items"]) - 1,
      ([r["text"] for r in before["items"]], [r["text"] for r in after["items"]]))

fx = tmp / "fixture.json"
fx.write_text(json.dumps({"eid": EID, "pay": pids[0], "meta": j("get", "/api/meta"), "before": before, "after": after}), encoding="utf-8")
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, fetched = [];
let saved = false, slow = null, drawn = 0;
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: false, textContent: "", dataset: {}, classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
  setAttribute() {}, getAttribute() { return null; }, removeAttribute() {}, focus() {}, scrollIntoView() {}, remove() {}, querySelectorAll() { return []; },
  querySelector() { return null; }, addEventListener() {}, contains() { return false; } };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], addEventListener() {}, activeElement: null,
  getElementById: id => els[id] || null };
const reply = body => ({ ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(body)) });
async function fetch(path, init = {}) {
  fetched.push(`${init.method || "GET"} ${path}`);
  if (init.method && init.method !== "GET") { if (path.startsWith("/api/payments/")) saved = true; return reply({ ok: true, unread: 0 }); }
  if (path === "/api/meta") return reply(fx.meta);
  if (path === "/api/next") { if (slow) await slow; return reply(saved ? fx.after : fx.before); }
  if (path === "/api/events/count") return reply({ unread: saved ? 1 : 0 });
  return { ok: false, status: 404, json: async () => ({ error: "not stubbed: " + path }) };
}
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, Date,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: {} });
const run = code => vm.runInContext(code, ctx);
const wait = ms => new Promise(r => setTimeout(r, ms));
const reads = what => fetched.filter(f => f === "GET " + what).length;
const out = {};
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await wait(50);
  await run("readMeta().then(m => { state.meta = m; state.entity = " + fx.eid + "; })");
  run("menuNextEnsure(true)"); await wait(100);
  run("const __draw = render; render = (...a) => { globalThis.__drawn = (globalThis.__drawn || 0) + 1; return __draw(...a); }");
  out.n0 = run("state.menuNext.items.length"); out.c0 = run("JSON.stringify(menuCounts().overview)");
  // 3. a read reads nothing again
  await wait(600); out.boot = fetched.slice(); fetched.length = 0;
  await run(`api("/api/meta")`); await wait(600);
  out.afterGet = fetched.slice();
  // marking notifications read reads no Next up
  fetched.length = 0;
  await run(`api("/api/events/read", { json: { all: true } })`); await wait(600);
  out.afterMark = fetched.slice();
  // 1. a change saved: Next up and the bell read again straight after, no page drawn
  fetched.length = 0;
  await run(`api("/api/payments/${fx.pay}", { method: "DELETE" })`);
  await wait(700);
  out.afterSave = fetched.slice(); out.n1 = run("state.menuNext.items.length"); out.c1 = run("JSON.stringify(menuCounts().overview)");
  out.bell = el("tb-bell-n").textContent; out.drawn = run("globalThis.__drawn || 0");
  // 2. several saves close together are read once
  fetched.length = 0;
  for (let i = 0; i < 3; i++) await run(`api("/api/payments/${fx.pay}", { json: { note: "made-up" }, method: "PATCH" })`);
  await wait(700);
  out.afterThree = fetched.slice();
  // 4. a forced read while one is out reads again once it is back
  fetched.length = 0;
  let open; slow = new Promise(r => { open = r; });
  run("menuNextEnsure(true)"); await wait(20); run("menuNextEnsure(true)"); await wait(20);
  out.whileOut = reads("/api/next");
  slow = null; open(); await wait(200);
  out.again = reads("/api/next");
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
node = shutil.which("node")
check("Node.js is there to run the page", node is not None)
res = subprocess.run([node, str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True, encoding="utf-8", timeout=120)
o = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
check("the page script ran", o is not None, res.stderr[-1200:])
if o:
    check("(the menu's numbers start from the Next up rows before)", o["n0"] == len(before["items"]), o)
    check("1. a change saved reads Next up and the bell's number again straight after it",
          "GET /api/next" in o["afterSave"] and "GET /api/events/count" in o["afterSave"], o["afterSave"])
    check("...the menu's numbers follow: one to do fewer", o["n1"] == len(after["items"]) and json.loads(o["c1"])["n"] == json.loads(o["c0"])["n"] - 1,
          (o["c0"], o["c1"]))
    check("...the bell's number too", o["bell"] == "1", o["bell"])
    check("...with no page drawn for it", o["drawn"] == 0, o["drawn"])
    check("2. three saves close together are read once", o["afterThree"].count("GET /api/next") == 1 and o["afterThree"].count("GET /api/events/count") == 1,
          o["afterThree"])
    check("3. a read (GET) reads nothing again", "GET /api/next" not in o["afterGet"] and "GET /api/events/count" not in o["afterGet"], o["afterGet"])
    check("...nor does marking notifications read", "GET /api/next" not in o["afterMark"], o["afterMark"])
    check("4. a forced read asked while one is out waits, then reads again once it is back", o["whileOut"] == 1 and o["again"] == 2, (o["whileOut"], o["again"]))

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "menu_after_save_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
