"""Customers overdue and Suppliers due for a Kept here company with no books (review R43), on made-up records only.

They said "None" for such a company, as if it owed and was owed nothing, and All companies added it in as zero. Checked
here:
  - the server: a Kept here company with nothing in its books gives "No books kept here" on both cards (Profit or loss
    keeps its "No books yet"); once its books hold an opening it is counted as before ("No balances" when nothing is
    owed); a company kept in SQL is unchanged;
  - the page (run in Node): the company's row reads "No books kept here", never "None"; the All companies total is the
    other companies' alone and says it leaves that company out; one company alone shows "No books kept here".

Run: .venv\\Scripts\\python -m synthetic_tests.overview_no_books_here_test
"""
import json
import os
import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-overview-no-books-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db, overview as ov  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QZA", "name": "Quillmoor Zinnia Sdn Bhd", "accounts": [{"label": "Zinnia main", "bank": "Sample Bank", "number": "000-901"}]},
    {"code": "KHB", "name": "Kestrelvale Holm Bhd", "uses_sql": False,
     "accounts": [{"label": "Holm main", "bank": "Sample Bank", "number": "000-902"}]},
]}), encoding="utf-8")

failures, passed = [], []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    (passed if ok else failures).append(name)
    if not ok and detail != "":
        print("     " + str(detail)[:1500])


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
meta = c.get(BASE + "/api/meta", headers=H).get_json()
ents = {e["code"]: e for e in meta["entities"]}
QZA, KHB = ents["QZA"]["id"], ents["KHB"]["id"]
M = db.current_cycle()
TODAY = date.today()

con = db.connect()
E = lambda i: con.execute("SELECT * FROM entities WHERE id = ?", (i,)).fetchone()
for card in ("customers", "suppliers"):
    got = getattr(ov, card)(con, E(KHB), M, TODAY)
    check(f"{card}: a Kept here company with no books says No books kept here", got == {"empty": "No books kept here"}, got)
check("Profit or loss keeps its No books yet", ov.pl(con, E(KHB), M, TODAY) == {"empty": "No books yet"})
check("a company kept in SQL with nothing fetched is unchanged",
      ov.customers(con, E(QZA), M, TODAY) == {"empty": "Nothing fetched from SQL yet"})
con.close()

con = db.connect()
con.arm("user", "test: an opening kept here")
con.execute("""INSERT INTO ledger_openings (entity_id, account_code, account_name, as_of, dr_sen, cr_sen, source, set_at)
               VALUES (?, '310-001', 'Bank - sample', ?, 100000, 0, 'here', ?)""", (KHB, f"{M}-01", db.now()))
con.commit()
con.disarm()
got = ov.customers(con, E(KHB), M, TODAY)
check("once its books hold an opening it is counted as before (No balances when nothing is owed)",
      got.get("empty") == "No balances" and got.get("overdue_sen") == 0, got)
con.close()

# ---- the page, in Node ----
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath] = process.argv.slice(2);
const els = {};
const el = id => els[id] ||= { id, innerHTML: "", value: "", hidden: false, textContent: "", dataset: {}, classList: { add() {}, remove() {} },
  setAttribute() {}, getAttribute() { return null; }, focus() {}, scrollIntoView() {}, querySelectorAll() { return []; }, querySelector() { return null; },
  addEventListener() {}, contains() { return false; } };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, addEventListener() {}, activeElement: null };
const fetch = async () => ({ ok: false, status: 500, json: async () => ({ error: "not stubbed" }) });
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: {} });
const run = code => vm.runInContext(code, ctx);
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await new Promise(r => setTimeout(r, 30));
  run(`state.view = "overview"; state.entity = 1; state.month = "2026-11"; state.addr = { all: true, id: null, params: {} }`);
  const co = (id, code, kind, more) => ({ entity_id: id, code, kind, kind_label: kind === "sql" ? "Kept in SQL Account" : "Kept here", ...more });
  const calm = (card, cs) => run(`ovCalm(${JSON.stringify(card)}, ${JSON.stringify({ companies: cs })})`);
  const out = {};
  const sql = { overdue_sen: 250000, overdue_count: 2, due_sen: 70000, due_count: 1, before_tracking_sen: 0, before_tracking_count: 0, count: 3, days: 14, sql_to: "2026-11-17", stale: false };
  const nob = { empty: "No books kept here" };
  out.cus_all = calm("customers", [co(1, "QZA", "sql", sql), co(2, "KHB", "here", nob)]);
  out.sup_all = calm("suppliers", [co(1, "QZA", "sql", sql), co(2, "KHB", "here", nob)]);
  out.cus_two = calm("customers", [co(1, "QZA", "sql", sql), co(3, "QZB", "sql", { ...sql, overdue_sen: 100000 }), co(2, "KHB", "here", nob)]);
  out.cus_all_none = calm("customers", [co(1, "QZA", "sql", { empty: "Nothing fetched from SQL yet" }), co(2, "KHB", "here", nob)]);
  run(`state.addr = { all: false, id: null, params: {} }; state.entity = 2`);
  out.cus_one = calm("customers", [co(2, "KHB", "here", nob)]);
  out.sup_one = calm("suppliers", [co(2, "KHB", "here", nob)]);
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
res = subprocess.run([shutil.which("node"), str(probe), app_bundle(tmp / "app.js")], capture_output=True, text=True,
                     encoding="utf-8", timeout=120)
o = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
check("the page script ran", o is not None, res.stderr[-1500:])
if o:
    html = lambda v: v if isinstance(v, str) else json.dumps(v)
    ca, sa = html(o["cus_all"]), html(o["sup_all"])
    check("Customers overdue, All companies: KHB's row says No books kept here, not None",
          "No books kept here" in ca and ">None<" not in ca, ca)
    check("...the total is QZA's alone and says it leaves KHB out", "RM 2,500" in ca and "leaves out KHB: no books kept here" in ca, ca)
    check("Suppliers due, All companies: the same", "No books kept here" in sa and "leaves out KHB: no books kept here" in sa
          and "RM 2,500 overdue" in sa, sa)
    c2 = html(o["cus_two"])
    check("two SQL companies are added up, KHB left out and named", "RM 3,500" in c2 and "leaves out KHB: no books kept here" in c2, c2)
    cn = html(o["cus_all_none"])
    check("with nothing to add up, the card says each company's words, never None", "No books kept here" in cn and ">None<" not in cn, cn)
    check("one company alone: No books kept here", "No books kept here" in html(o["cus_one"]) and "No books kept here" in html(o["sup_one"])
          and "No balances over 30 days" not in html(o["cus_one"]), (o["cus_one"], o["sup_one"]))

readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "overview_no_books_here_test" in readme)
check("the README says so", "No books kept here" in readme)
print(f"\n{len(passed)} passed, {len(failures)} failed")
if failures:
    raise SystemExit(1)
