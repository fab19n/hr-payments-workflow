"""Books > Balance sheet hides the From date, which it ignores, and calls To "As at" (review R53), on made-up records only.

The balance sheet is at one day, but the period bar kept showing From beside it. Now:
1. on the Balance sheet tab From is hidden and To reads "As at";
2. back on another tab (Trial balance) From shows again, To reads "To", and the From typed is still in its box;
3. the bar has the From field and the To words named, so the page can do that.

Run: .venv\\Scripts\\python -m synthetic_tests.books_as_at_bar_test
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-books-as-at-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8776}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle, app_source  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QAS", "name": "Quillmere Asat Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-882"}]},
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
routes = {"/api/meta": get("/api/meta")}
for path in (f"/api/books/balance-sheet?entity={EID}&as_at=2026-06-30",
             f"/api/books/trial-balance?entity={EID}&from=2026-01-01&to=2026-06-30&rollup=0"):
    routes[path] = get(path)
    check(f"(the server answers {path.split('?')[0]})", "__status" not in routes[path], routes[path])

fx = tmp / "fixture.json"
fx.write_text(json.dumps({"eid": EID, "routes": routes}), encoding="utf-8")
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, fetched = [];
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: false, textContent: "", dataset: {},
  classList: { add() {}, remove() {}, contains() { return false; }, toggle() {} }, addEventListener() {},
  querySelectorAll() { return []; }, querySelector() { return null; }, setAttribute(k, v) { this["@" + k] = v; }, getAttribute(k) { return this["@" + k] ?? null; },
  removeAttribute(k) { delete this["@" + k]; }, focus() {}, remove() {}, scrollIntoView() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], getElementById: id => els[id] || null,
  addEventListener() {}, createElement: () => el("made-" + Math.random()) };
async function fetch(path) {
  fetched.push(path);
  const r = fx.routes[path];
  if (r === undefined) return { ok: false, status: 404, json: async () => ({ error: "Not stubbed: " + path }) };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(r)) };
}
const ctx = vm.createContext({ document, fetch, FormData: class { append() {} }, console, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} } });
const run = code => vm.runInContext(code, ctx);
const pause = () => new Promise(r => setTimeout(r, 30));
const out = {};
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await pause();
  out.bar = run(`bkBar({ from: "2026-01-01", to: "2026-06-30" })`);
  const show = async (tab, from) => {
    run(`state.view = "books"; state.entity = ${fx.eid}; render.company = ${fx.eid}; state.month = "2026-06"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} };
         Object.assign(state.books, { entity: ${fx.eid}, tab: ${JSON.stringify(tab)}, from: ${JSON.stringify(from)}, to: "2026-06-30" });`);
    await run("render()"); await pause(); await pause();
    return { fromHidden: el("bk-from-f").hidden, toWords: el("bk-to-w").textContent, from: el("bk-from").value, body: el("booksBody").innerHTML.slice(0, 400) };
  };
  out.bs = await show("bs", "2026-01-01");
  out.tb = await show("tb", "2026-01-01");
  out.fetched = fetched;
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
    check("1. the Balance sheet tab hides From", o["bs"]["fromHidden"] is True, o["bs"])
    check("...and calls To \"As at\"", o["bs"]["toWords"] == "As at", o["bs"])
    check("...and is drawn, at the as-at day", any("balance-sheet" in p and "as_at=2026-06-30" in p for p in o["fetched"]), o["fetched"])
    check("2. the Trial balance tab shows From again", o["tb"]["fromHidden"] is False, o["tb"])
    check("...and calls To \"To\"", o["tb"]["toWords"] == "To", o["tb"])
    check("...with the From still in its box", o["tb"]["from"] == "2026-01-01", o["tb"])
    check("3. the bar names its From field and its To words", 'id="bk-from-f"' in o["bar"] and '<span id="bk-to-w">To</span>' in o["bar"], o["bar"][:600])

src = app_source()
check("only the Books page sets it (the parties and statutory pages share the bar, with no Balance sheet)", src.count("bkAsAtBar(") == 2, src.count("bkAsAtBar("))

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "books_as_at_bar_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
