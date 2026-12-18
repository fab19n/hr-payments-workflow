"""The Payroll page's words for where the workbook goes (review R60), on made-up records only.

The page said "<Month> isn't set up for <code>" whenever no checklist item of the month asked for the payroll summary,
so a month that was set up, and even filed, read as not set up. Now GET /api/payroll-check says whether the month is set
up and when it was filed, and the page says:
1. a month not set up: "<Month> isn't set up for <code>, so the workbook is kept but not filed on a checklist item";
2. a month set up with no item asking for the payroll summary: "No checklist item of <Month> asks for the payroll
   summary", never "isn't set up";
3. a month whose item asks for it: filed on that item, as before;
4. a filed month: says it is filed, on which day, and that its workbook can't be checked again until it is reopened on
   the Monthly checklist (an upload is refused then, as before).

Run: .venv\\Scripts\\python -m synthetic_tests.payroll_month_wording_test
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-payroll-month-wording-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8783}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_source  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "PLV", "name": "Pellvane Orrick Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-771"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626
EID = c.get(BASE + "/api/meta", headers=H).get_json()["entities"][0]["id"]


def run(*statements):
    con = db.connect()
    con.arm("user", "test: made-up records")
    for sql, args in statements:
        con.execute(sql, args)
    con.commit()
    con.disarm()
    con.close()


def page(month):
    r = c.get(BASE + f"/api/payroll-check?entity_id={EID}&month={month}", headers=H)
    assert r.status_code == 200, (month, r.status_code, r.data[:300])
    return r.get_json()


NOW = db.now()
run(("DELETE FROM tasks WHERE entity_id = ? AND month IN ('2031-03', '2031-04', '2031-05')", (EID,)),
    ("INSERT INTO months (entity_id, month, generated_at) VALUES (?, '2031-03', ?) ON CONFLICT (entity_id, month) DO NOTHING", (EID, NOW)),
    ("INSERT INTO months (entity_id, month, generated_at, closed_at) VALUES (?, '2031-04', ?, '2031-05-08T10:00:00') "
     "ON CONFLICT (entity_id, month) DO UPDATE SET closed_at = excluded.closed_at", (EID, NOW)),
    ("INSERT INTO months (entity_id, month, generated_at) VALUES (?, '2031-05', ?) ON CONFLICT (entity_id, month) DO NOTHING", (EID, NOW)))
run(("INSERT INTO tasks (entity_id, month, code, title, due_date, required_docs) VALUES (?, '2031-05', 'payroll-calc', 'Payroll calculation', '2031-05-20', ?)",
     (EID, json.dumps(["payroll"]))),)
run(("DELETE FROM tasks WHERE entity_id = ? AND month IN ('2031-03', '2031-04')", (EID,)),)

none, setup, filed, item = page("2031-02"), page("2031-03"), page("2031-04"), page("2031-05")
check("a month not set up says so (set_up false, not filed)", none["set_up"] is False and not none["filed"] and none["task"] is None, none)
check("a month set up with no payroll summary item is set up, not filed", setup["set_up"] is True and not setup["filed"] and setup["task"] is None, setup)
check("a filed month says when it was filed", filed["set_up"] is True and str(filed["filed"]).startswith("2031-05-08") and filed["task"] is None, filed)
check("a month whose item asks for the payroll summary names it", item["set_up"] is True and item["task"] and item["task"]["title"] == "Payroll calculation", item)

# The page's own words, the where line run in Node on each reply.
APP = app_source()
m = re.search(r"^  const where = \(r\.task.*?;\r?$", APP, re.M | re.S)
check("the Payroll page words where the workbook goes from set_up and filed", bool(m))
base = re.search(r"^const fmtDate = .*?;$", APP, re.M)
months = re.search(r"^const MONTHS = .*?;$", APP, re.M)
if m and base and months:
    probe = tmp / "page.js"
    probe.write_text(f"""const esc = s => String(s);
{months.group(0)}
{base.group(0)}
const say = (r) => {{ const label = r.label, code = "PLV";
{m.group(0)}
return where; }};
console.log(JSON.stringify({json.dumps([none, setup, filed, item])}.map(say)));
""", encoding="utf-8")
    out = subprocess.run([shutil.which("node") or "node", str(probe)], capture_output=True, text=True, encoding="utf-8")
    check("(the page's code runs in Node)", out.returncode == 0, out.stderr[-600:])
    w = json.loads(out.stdout or "[]") or ["", "", "", ""]
    check("not set up: says the month isn't set up", "February 2031 isn't set up for PLV" in w[0], w[0])
    check("set up: says no checklist item asks for the payroll summary, never isn't set up",
          "No checklist item of March 2031 asks for the payroll summary" in w[1] and "isn't set up" not in w[1], w[1])
    check("filed: says it is filed, on which day, and to reopen it on the Monthly checklist",
          "isn't set up" not in w[2] and "April 2031 is filed for PLV (8 May 2031)" in w[2] and "reopened on the Monthly checklist" in w[2], w[2])
    check("with the item: filed on it, as before", "on the checklist item <b>Payroll calculation</b>" in w[3] and "isn't set up" not in w[3], w[3])
else:
    check("(fmtDate and MONTHS found in the page script)", False)

readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "payroll_month_wording_test" in readme)

print()
print("FAILED: " + ", ".join(failures) if failures else "All payroll month wording checks passed.")
raise SystemExit(1 if failures else 0)
