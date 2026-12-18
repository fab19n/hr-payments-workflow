"""The Overview's Still to pay card for a month not set up (review R55), on made-up records only.

It said "No checklist for this month yet", which is the Checklist card's sentence and doesn't say what to do. Now it has
its own: "January 2027 isn't set up yet: set it up on the Monthly checklist to see what is still to pay", from the server
for each company whose month isn't set up, and the same on the page when the card has nothing else to say. A month that
is set up still gives its figure; the Checklist card keeps its own sentence.

Run: .venv\\Scripts\\python -m synthetic_tests.overview_funds_not_set_up_test
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-funds-not-set-up-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8775}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QFN", "name": "Quillmere Funds Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-641"}]},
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
    return r.status_code, r.get_json(silent=True) or {}


_, meta = j("get", "/api/meta")
EID = meta["entities"][0]["id"]
SENTENCE = "January 2027 isn't set up yet: set it up on the Monthly checklist to see what is still to pay"
code, out = j("get", f"/api/overview/funds?month=2027-01&entity_id={EID}")
co = (out.get("companies") or [{}])[0]
check("a month not set up: the card says it isn't set up, naming the month and where to set it up",
      code == 200 and co.get("set_up") is False and co.get("empty") == SENTENCE, (code, out))
check("...never the Checklist card's sentence", "No checklist" not in json.dumps(out))
_, ck = j("get", f"/api/overview/checklist?month=2027-01&entity_id={EID}")
check("(the Checklist card keeps its own sentence)", (ck.get("companies") or [{}])[0].get("empty") == "No checklist for this month yet", ck)
code, opened = j("post", "/api/months/open", json={"entity_id": EID, "month": "2027-01"})
check("(the month is set up)", code == 200, opened)
_, out2 = j("get", f"/api/overview/funds?month=2027-01&entity_id={EID}")
co2 = (out2.get("companies") or [{}])[0]
check("a month set up gives its figure, no sentence", co2.get("set_up") is True and "empty" not in co2 and "bills_to_pay" in co2, out2)

# ---------- the page ----------
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const el = id => ({ id, innerHTML: "", textContent: "", value: "", dataset: {}, hidden: false, classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
  addEventListener() {}, setAttribute() {}, getAttribute() { return null; }, removeAttribute() {}, querySelector() { return null; }, querySelectorAll() { return []; }, focus() {} });
const document = { querySelector: () => el("x"), querySelectorAll: () => [], getElementById: () => null, addEventListener() {} };
const ctx = vm.createContext({ document, fetch: () => new Promise(() => {}), console, setTimeout, clearTimeout, URLSearchParams, FormData: class {}, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} } });
const run = code => vm.runInContext(code, ctx);
run(fs.readFileSync(appPath, "utf8"));
ctx.__meta = fx.meta; ctx.__one = fx.one;
run(`state.meta = __meta; state.view = "overview"; state.entity = ${fx.eid}; state.month = "2027-01"; state.addr = { all: false, id: null, params: {} };`);
const out = {};
out.default = run(`OV_CARDS.funds.empty()`);
out.card = run(`ovCalm("funds", __one)`);
process.stdout.write(JSON.stringify(out));
"""
(tmp / "probe.js").write_text(PROBE, encoding="utf-8")
(tmp / "fx.json").write_text(json.dumps({"eid": EID, "meta": meta, "one": out}), encoding="utf-8")
node = shutil.which("node")
check("Node.js is there to run the page", node is not None)
res = subprocess.run([node, str(tmp / "probe.js"), app_bundle(tmp / "app.js"), str(tmp / "fx.json")], capture_output=True, text=True, encoding="utf-8", timeout=120)
o = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
check("the page script ran", o is not None, res.stderr[-1200:])
if o:
    check("the card's own words for a month not set up name the month on show", o["default"] == SENTENCE, o["default"])
    check("the card shows the sentence", "set it up on the Monthly checklist to see what is still to pay" in o["card"]
          and "January 2027 isn" in o["card"], o["card"][-800:])
    check("...and never No checklist for this month yet", "No checklist for this month yet" not in o["card"], o["card"][-800:])

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "overview_funds_not_set_up_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
