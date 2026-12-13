"""Search with a company or month that isn't in the records searches nothing and says so (review R26), on made-up
records only.

GET /api/search took a company that isn't in the records (an old saved search, a company since deleted) as all
companies, and a month that isn't one as all months, so the search widened without saying so. Now:
1. a company id that isn't in the records, or isn't a number, finds nothing and says so (scope.unknown), never every
   company's records;
2. a month that isn't one (2026-13, 'soon') finds nothing and says so;
3. all, or no company and no month, still search everything; a real company and month search only them;
4. the palette says "Nothing was searched" with the reason and offers Search all months and companies (the page script
   run in Node on the route's real reply).

Run: .venv\\Scripts\\python -m synthetic_tests.search_unknown_scope_test
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-search-unknown-scope-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8775}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QZD", "name": "Quorvale Zedmark Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-301"}]},
    {"code": "QZX", "name": "Quorvale Zixmoor Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-302"}]},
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


ids = {e["code"]: e["id"] for e in j("get", "/api/meta")["entities"]}
M = db.current_cycle()
for code in ids:
    j("post", "/api/months/open", json={"entity_id": ids[code], "month": M})
    j("post", "/api/payments", json={"entity_id": ids[code], "month": M, "description": f"Made-up glazier visit {code}", "category": "other",
                                     "direction": "out", "due_date": f"{M}-20", "amount": 310})


def found(entity_id, month):
    r = j("get", f"/api/search?q=glazier&entity_id={entity_id}&month={month}")
    return r, sorted(row["title"] for g in r["groups"] for row in g["rows"])


ghost = max(ids.values()) + 50
for eid in (ghost, "QZD", "1.5"):
    r, rows = found(eid, "all")
    check(f"1. company {eid!r} not in the records finds nothing", rows == [], rows)
    check("...and says so", "isn't in the records" in (r["scope"].get("unknown") or "") and r["scope"]["entity_id"] is None, r["scope"])
for bad in ("2026-13", "soon"):
    r, rows = found("all", bad)
    check(f"2. month {bad!r} finds nothing", rows == [], rows)
    check("...and says so", "isn't a month" in (r["scope"].get("unknown") or ""), r["scope"])
r, rows = found("all", "all")
check("3. all companies and all months search everything", rows == ["Made-up glazier visit QZD", "Made-up glazier visit QZX"] and not r["scope"]["unknown"], rows)
r, rows = found("", "")
check("...as do no company and no month", len(rows) == 2 and not r["scope"]["unknown"], rows)
r, rows = found(ids["QZD"], M)
check("...a real company and month search only them", rows == ["Made-up glazier visit QZD"] and r["scope"]["month"] == M, (rows, r["scope"]))
reply, _ = found(ghost, "all")

fx = tmp / "fixture.json"
fx.write_text(json.dumps({"reply": reply}), encoding="utf-8")
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {};
const el = id => els[id] ||= { id, innerHTML: "", value: "", textContent: "", dataset: {}, classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
  setAttribute() {}, getAttribute() { return null; }, removeAttribute() {}, focus() {}, contains() { return false; }, querySelectorAll() { return []; }, querySelector() { return null; }, addEventListener() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], addEventListener() {}, activeElement: null, getElementById: id => els[id] || null };
const fetch = async () => ({ ok: false, status: 404, json: async () => ({ error: "not stubbed" }) });
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, Date,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: {} });
const run = code => vm.runInContext(code, ctx);
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await new Promise(r => setTimeout(r, 50));
  run(`state.meta = state.meta || { entities: [] }; CP.open = true; CP.q = "glazier"; CP.co = "999"; CP.mo = "all"; CP.loading = false; CP.err = null; CP.res = ${JSON.stringify(fx.reply)}; cpPaint();`);
  process.stdout.write(JSON.stringify({ extra: el("cp-extra").innerHTML, status: el("cp-status").textContent }));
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
    check("4. the palette says nothing was searched, and why", "Nothing was searched" in o["extra"] and "isn&#39;t in the records" in o["extra"].replace("'", "&#39;"), o["extra"])
    check("...offers Search all months and companies", 'data-cp-widen="1"' in o["extra"], o["extra"])
    check("...and never 'Nothing matches'", "Nothing matches" not in o["extra"], o["extra"])
    check("...and its status line says so too", o["status"].startswith("Nothing was searched."), o["status"])

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "search_unknown_scope_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
