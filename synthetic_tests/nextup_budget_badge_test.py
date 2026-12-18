"""Next up rows count on the menu item of the page their Go opens (review R58), on made-up records only. It checks:
  - a row of payments to pay by a day (rule 5), whose Go opens the Budget as at today, belongs to the Budget (page
    payments/budget), so the side menu counts it on the Budget's badge, not the Payments register's;
  - a row of pay-type payments (rule 5 too), whose Go opens the Payments register, stays on the Payments register;
  - every row's area is the area of its page, and the page is one the side menu has (so its badge can be drawn).

Run: .venv\\Scripts\\python -m synthetic_tests.nextup_budget_badge_test
"""
import json
import os
import re
import shutil
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-nextup-budget-badge-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8795}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_source  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QXB", "name": "Quillmoor Brook Sdn Bhd", "accounts": [{"label": "Brook daily", "bank": "Sample Bank", "number": "000-831"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900].encode("ascii", "backslashreplace").decode())


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def j(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:600])
    return r.get_json()


meta = j("get", "/api/meta")
E = meta["entities"][0]
EID, ACCT = E["id"], E["accounts"][0]["id"]
M = db.current_cycle()
TODAY = date.today().isoformat()
j("post", "/api/months/open", json={"entity_id": EID, "month": M})
for desc, cat in (("Brook water - sample", "utility"), ("Brook staff salary - sample", "salary")):
    j("post", "/api/payments", json={"entity_id": EID, "month": M, "description": desc, "category": cat, "amount": 410,
                                      "account_id": ACCT, "due_date": TODAY})

rows = [r for r in j("get", f"/api/next?entity_id={EID}")["items"] if r["rule"] == 5]
to_budget = [r for r in rows if r["go"].get("view") == "budget"]
to_register = [r for r in rows if r["go"].get("view") == "entity"]
check("the made-up month has a row to pay by today that opens the Budget, and a pay row that opens the register",
      len(to_budget) == 1 and len(to_register) == 1, [(r["text"], r["go"]) for r in rows])
check("a row whose Go opens the Budget counts on the Budget", all(r["page"] == "payments/budget" and r["area"] == "payments" for r in to_budget),
      [(r["page"], r["area"]) for r in to_budget])
check("a row whose Go opens the Payments register stays on the Payments register",
      all(r["page"] == "payments/register" and r["area"] == "payments" for r in to_register), [(r["page"], r["area"]) for r in to_register])
every = j("get", "/api/next")["items"]
menu = set(re.findall(r'\{ page: "([\w/-]+)", view:', app_source()))
check("every row's area is its page's, and its page is on the side menu", every and all(r["area"] == r["page"].split("/")[0] and r["page"] in menu for r in every),
      [(r["rule"], r["page"], r["area"]) for r in every if r["page"] not in menu or r["area"] != r["page"].split("/")[0]])
check("the side menu has the Budget's page, so its badge can be drawn", "payments/budget" in menu, sorted(menu)[:20])

shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\nnextup_budget_badge_test: all passed")
