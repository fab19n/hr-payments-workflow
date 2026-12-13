"""Profit and loss with Months ticked over too long a period keeps the Months tick-box on screen (review R24), on made-up
records only.

Books > Profit and loss with Months ticked and a period over 24 months is refused ("Months are shown for up to 24
months at a time"). The refusal took the report's place and the tick-box with it, so Months couldn't be unticked. Now:
1. the refusal is said in place, with the Months tick-box beside it, ticked;
2. unticking it asks for the period as one total (columns=total), and the report is drawn;
3. another refusal (the balance sheet's, or Profit and loss with Months not ticked) has no tick-box beside it.

Run: .venv\\Scripts\\python -m synthetic_tests.books_months_box_test
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-books-months-box-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8773}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QMB", "name": "Quillmere Boxwood Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-881"}]},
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


def get(path):
    r = client.get(BASE + path, headers=H)
    body = r.get_json()
    return body if r.status_code == 200 else {"__status": r.status_code, **(body or {})}


EID = get("/api/meta")["entities"][0]["id"]
P = f"entity={EID}&from=2023-01-01&to=2026-12-31"
routes = {"/api/meta": get("/api/meta")}
for cols in ("month", "total"):
    routes[f"/api/books/profit-and-loss?{P}&columns={cols}"] = get(f"/api/books/profit-and-loss?{P}&columns={cols}")
routes[f"/api/books/balance-sheet?entity={EID}&as_at=2026-13-40"] = get(f"/api/books/balance-sheet?entity={EID}&as_at=2026-13-40")
check("(the server refuses Months over 24 months)", routes[f"/api/books/profit-and-loss?{P}&columns=month"].get("__status") == 400
      and "24 months" in routes[f"/api/books/profit-and-loss?{P}&columns=month"].get("error", ""), routes[f"/api/books/profit-and-loss?{P}&columns=month"])
check("(and gives the period as one total)", "__status" not in routes[f"/api/books/profit-and-loss?{P}&columns=total"])
check("(and refuses a balance sheet at a day that isn't one)", routes[f"/api/books/balance-sheet?entity={EID}&as_at=2026-13-40"].get("__status") == 400)

fx = tmp / "fixture.json"
fx.write_text(json.dumps({"eid": EID, "routes": routes}), encoding="utf-8")
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, docListeners = {}, fetched = [];
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: false, textContent: "", dataset: {},
  classList: { add() {}, remove() {}, contains() { return false; }, toggle() {} }, addEventListener() {},
  querySelectorAll() { return []; }, querySelector() { return null; }, setAttribute(k, v) { this["@" + k] = v; }, getAttribute(k) { return this["@" + k] ?? null; },
  removeAttribute(k) { delete this["@" + k]; }, focus() {}, remove() {}, scrollIntoView() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], getElementById: id => els[id] || null,
  addEventListener(t, f) { (docListeners[t] ||= []).push(f); }, createElement: () => el("made-" + Math.random()) };
async function fetch(path, init = {}) {
  fetched.push(path);
  const r = fx.routes[path];
  if (r === undefined) return { ok: false, status: 404, json: async () => ({ error: "Not stubbed: " + path }) };
  if (r.__status) return { ok: false, status: r.__status, json: async () => JSON.parse(JSON.stringify(r)) };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(r)) };
}
const ctx = vm.createContext({ document, fetch, FormData: class { append() {} }, console, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} } });
const run = code => vm.runInContext(code, ctx);
const pause = () => new Promise(r => setTimeout(r, 30));
const fire = async (type, target) => { for (const f of docListeners[type] || []) await f({ target, preventDefault() {}, stopPropagation() {} }); await pause(); await pause(); };
const out = {};
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await pause();
  const show = async (tab, months, asAt) => {
    run(`state.view = "books"; state.entity = ${fx.eid}; render.company = ${fx.eid}; state.month = "2026-06"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} };
         Object.assign(state.books, { entity: ${fx.eid}, tab: ${JSON.stringify(tab)}, months: ${months}, from: "2023-01-01", to: ${JSON.stringify(asAt || "2026-12-31")} });`);
    await run("render()"); await pause(); await pause(); return el("booksBody").innerHTML; };
  out.refused = await show("pl", true);
  fetched.length = 0;
  await fire("change", { id: "bkMonths", checked: false });
  out.after = el("booksBody").innerHTML; out.asked = fetched.slice(); out.months = run("state.books.months");
  out.bs = await show("bs", true, "2026-13-40");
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
    check("1. the refusal is said in place", "Months are shown for up to 24 months at a time" in o["refused"], o["refused"][:1200])
    check("...with the Months tick-box beside it, ticked", 'id="bkMonths" checked' in o["refused"], o["refused"][:1200])
    check("2. unticking it asks for the period as one total", o["months"] is False and any("columns=total" in p for p in o["asked"]), o["asked"])
    check("...and the report for the period is drawn in the refusal's place", "Profit and loss, 1 Jan 2023 to 31 Dec 2026" in o["after"]
          and "24 months at a time. Choose" not in o["after"], o["after"][:1500])
    check("3. the balance sheet's refusal has no tick-box beside it", "bkMonths" not in o["bs"] and "banner warn" in o["bs"], o["bs"][:800])

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "books_months_box_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
