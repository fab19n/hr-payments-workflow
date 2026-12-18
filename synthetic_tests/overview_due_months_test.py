"""The Overview's Due and overdue card links to every month it counts (review R57), on made-up records only.

The card counts the payments out not paid yet, overdue or due in the next 7 days, from every open month, but its link
opened only the oldest month's Payments register, and the register shows one month at a time. So the card counted
November's bills while its link opened October's list. Now the server gives the months it counts, oldest first, each
with how many ([{month, n}]), and when they are more than one the card adds a link per month to that month's Not paid
tab ("By month: October 2026 (1), November 2026 (2)"; with All companies, each company's line named by its code). A
company whose count is in one month gets no such line: the card's link opens that month, as before. A filed month is not
counted, so it has no link. The card's own link opens the oldest month it counts, the first listed, even when a later
month's payment falls due before an older month's (link_month was the month of the first by due date).

Run: .venv\\Scripts\\python -m synthetic_tests.overview_due_months_test
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-due-months-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8795}), encoding="utf-8")  # never the live app's port

from hrp import config, db, overview as ov  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QDM", "name": "Quillmere Duemonths Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-651"}]},
    {"code": "QDO", "name": "Quillmere Onemonth Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-652"}]},
    {"code": "QDL", "name": "Quillmere Latedue Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-653"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:1200].encode("ascii", "backslashreplace").decode())


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def j(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == 200, (path, r.status_code, r.data[:600])
    return r.get_json(silent=True) or {}


IDS = {r["code"]: r["id"] for r in q("SELECT id, code FROM entities")}
ACCT = {r["entity_id"]: r["id"] for r in q("SELECT id, entity_id FROM accounts")}
con = db.connect()
con.arm("user", "test: tracked from September")
con.execute("UPDATE entities SET first_month = '2026-09'")
con.commit()
con.disarm()
TODAY = date(2026, 11, 20)


def bill(code, month, desc, amount, due):
    eid = IDS[code]
    j("post", "/api/months/open", json={"entity_id": eid, "month": month})
    return j("post", "/api/payments", json={"entity_id": eid, "month": month, "description": desc, "category": "utility",
                                            "amount": amount, "account_id": ACCT[eid], "due_date": due})


bill("QDM", "2026-09", "Sample Lampu Bill", 40, "2026-09-15")      # a filed month: never counted
bill("QDM", "2026-10", "Sample Air Bill", 55, "2026-10-15")        # overdue
bill("QDM", "2026-11", "Sample Talian Bill", 120, "2026-11-05")    # overdue
bill("QDM", "2026-11", "Sample Sewa Bill", 900, "2026-11-22")      # due in the next 7 days
bill("QDO", "2026-11", "Sample Kertas Bill", 70, "2026-11-10")     # one month only
bill("QDL", "2026-11", "Sample Pagar Bill", 80, "2026-11-26")      # the older month, due later
bill("QDL", "2026-12", "Sample Pintu Bill", 95, "2026-11-21")      # the later month, due first
j("post", "/api/months/close", json={"entity_id": IDS["QDM"], "month": "2026-09", "closed": True})

with db.connect() as c:
    both = ov.card(c, "due", "2026-11", None, TODAY)
by = {x["code"]: x for x in both["companies"]}
dm, do = by["QDM"], by["QDO"]
check("(the card counts QDM's two overdue and one due soon, the filed month left out)", dm["overdue"]["n"] == 2 and dm["soon"]["n"] == 1, dm)
check("the card gives every month it counts, oldest first, with how many each holds",
      dm.get("months") == [{"month": "2026-10", "n": 1}, {"month": "2026-11", "n": 2}], dm.get("months"))
check("...a filed month is not among them", all(m["month"] != "2026-09" for m in dm.get("months") or []), dm.get("months"))
check("...its link still opens the oldest month", dm["link_month"] == "2026-10", dm["link_month"])
dl = by["QDL"]
check("the link opens the oldest month counted, the first listed, though a later month's payment falls due first",
      dl.get("months") == [{"month": "2026-11", "n": 1}, {"month": "2026-12", "n": 1}] and dl["link_month"] == "2026-11",
      (dl.get("months"), dl["link_month"]))
check("a company whose count is in one month gives that month alone", do.get("months") == [{"month": "2026-11", "n": 1}], do.get("months"))
check("...the months are counts only, never an amount", all(set(m) == {"month", "n"} for x in both["companies"] for m in x.get("months") or []))

# ---------- the page ----------
meta = j("get", "/api/meta")
one = {**both, "companies": [dm]}
only = {**both, "companies": [do]}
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
Object.assign(ctx, { __meta: fx.meta, __one: fx.one, __both: fx.both, __only: fx.only });
const at = (scope, all) => run(`state.meta = __meta; state.view = "overview"; state.entity = ${scope}; state.month = "2026-11"; state.addr = { all: ${all}, id: null, params: {} };`);
const out = {};
at(fx.qdm, false); out.one = run(`ovCalm("due", __one)`);
out.hrefs = run(`[ovHref("entity", ${fx.qdm}, { tab: "unpaid" }, "2026-10"), ovHref("entity", ${fx.qdm}, { tab: "unpaid" }, "2026-11")]`);
at(fx.qdo, false); out.only = run(`ovCalm("due", __only)`);
at(fx.qdm, true); out.both = run(`ovCalm("due", __both)`);
process.stdout.write(JSON.stringify(out));
"""
(tmp / "probe.js").write_text(PROBE, encoding="utf-8")
(tmp / "fx.json").write_text(json.dumps({"meta": meta, "one": one, "both": both, "only": only, "qdm": IDS["QDM"], "qdo": IDS["QDO"]}), encoding="utf-8")
node = shutil.which("node")
check("Node.js is there to run the page", node is not None)
res = subprocess.run([node, str(tmp / "probe.js"), app_bundle(tmp / "app.js"), str(tmp / "fx.json")], capture_output=True, text=True, encoding="utf-8", timeout=120)
o = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
check("the page script ran", o is not None, res.stderr[-1200:])
if o:
    oct_, nov = o["hrefs"]
    h = o["one"]
    check("(each month's address is its own register's Not paid tab)", "2026-10" in oct_ and "2026-11" in nov and "unpaid" in oct_ and oct_ != nov, o["hrefs"])
    check("one company over two months: a link to each month's Not paid list, with how many each holds",
          "By month: " in h and f'href="{oct_}">October 2026</a> (1)' in h and f'href="{nov}">November 2026</a> (2)' in h, h[-900:])
    check("...oldest first", h.find("October 2026</a>") < h.find("November 2026</a>"), h[-900:])
    check("...and the card's own link still opens the oldest month", f'id="ov-link-due" href="{oct_}"' in h, h[-400:])
    check("a company whose count is in one month: no month links, the card's link opens it", "ov-due-months" not in o["only"] and "By month" not in o["only"], o["only"][-600:])
    b = o["both"]
    box = re.search(r'<div class="ov-due-months">(.*?)</div>', b)
    box = box.group(1) if box else ""
    check("with All companies, the company over two months has its line named by its code; the other none",
          '<span class="ov-fine">QDM: ' in box and "October 2026</a> (1)" in box and "QDO" not in box and "By month" not in box, box or b[-900:])

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "overview_due_months_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
