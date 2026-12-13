"""The payment dialog's Details (review R29) and Remove this payment (review R44), on made-up records only.

1. Description, due date and type can be changed in the dialog's Details: saved as typed, with the voucher number kept as
   given even when the due date moves to another month. A blank description, a blank or half-typed due date and a type
   going the other way are refused.
2. In a filed month they are refused, as any other change.
3. Remove answers with the voucher number it cancelled.
4. The page: the Details show the three fields and send them; Remove asks first, naming the number cancelled for good
   and that the account lines go, and its message names the cancelled number.

Run: .venv\\Scripts\\python -m synthetic_tests.payment_details_edit_test
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-payment-details-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from synthetic_tests.appsource import app_source  # noqa: E402
from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXE", "name": "Example Edit Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-981"}]},
]}), encoding="utf-8")


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    print(f"PASS {name}")


def q(sql, args=()):
    with sqlite3.connect(config.DB_PATH) as r:
        r.row_factory = sqlite3.Row
        return [dict(x) for x in r.execute(sql, args)]


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(m, p, **kw):
    r = getattr(c, m)(BASE + p, headers=H, **kw)
    return r.status_code, r.get_json()


EID = q("SELECT id FROM entities WHERE code = 'EXE'")[0]["id"]
M = date.today().strftime("%Y-%m")
PREV, NEXT = db.shift_month(M, -1), db.shift_month(M, 1)
for m in (PREV, M):
    call("post", "/api/months/open", json={"entity_id": EID, "month": m})
cats = call("get", "/api/meta")[1]["categories"]
s, j = call("post", "/api/payments", json={"entity_id": EID, "month": M, "category": "other", "amount": 80,
                                           "description": "Made-up stationary", "due_date": f"{M}-10", "voucher_date": f"{M}-10"})
check("a payment is added with a number", s == 200 and j.get("voucher_no"), f"{s} {j}")
PID, NO = j["id"], j["voucher_no"]
pay = lambda pid=PID: q("SELECT description, due_date, category FROM payments WHERE id = ?", (pid,))[0]
number = lambda pid=PID: q("SELECT voucher_no FROM voucher_numbers WHERE payment_id = ? AND cancelled_at IS NULL", (pid,))
other = next(k for k in ("utility", "rent", "claim", "supplier") if k in cats and k != "other")

# ---------- 1. the three fields ----------
s, j = call("patch", f"/api/payments/{PID}", json={"description": "  Made-up stationery  ", "due_date": f"{NEXT}-05", "category": other})
check("description, due date and type are saved", s == 200 and pay() == {"description": "Made-up stationery", "due_date": f"{NEXT}-05",
                                                                          "category": other}, f"{s} {j} {pay()}")
check("the voucher number stays as given though the due date moved month", number() == [{"voucher_no": NO}], number())
for body, why in (({"description": "  "}, "a blank description"), ({"due_date": ""}, "a blank due date"),
                  ({"due_date": "2026-02-31"}, "a due date that isn't a date"), ({"category": "receipt"}, "a type for money received")):
    s, j = call("patch", f"/api/payments/{PID}", json=body)
    check(f"{why} is refused", s == 400 and pay()["description"] == "Made-up stationery", f"{s} {j}")

# ---------- 2. a filed month ----------
s, j = call("post", "/api/payments", json={"entity_id": EID, "month": PREV, "category": "other", "amount": 20,
                                           "description": "Made-up courier", "due_date": f"{PREV}-12", "voucher_date": f"{PREV}-12"})
OLD = j["id"]
s, j = call("post", "/api/months/close", json={"entity_id": EID, "month": PREV, "closed": True})
check("the month before is filed", s == 200, f"{s} {j}")
s, j = call("patch", f"/api/payments/{OLD}", json={"description": "Made-up courier fee"})
check("a filed month's payment keeps its description", s == 400 and "Reopen it" in j["error"] and pay(OLD)["description"] == "Made-up courier",
      f"{s} {j}")
s, j = call("patch", f"/api/payments/{OLD}", json={"due_date": f"{PREV}-20", "category": other})
check("...and its due date and type", s == 400 and pay(OLD)["due_date"] == f"{PREV}-12", f"{s} {j}")

# ---------- 3. Remove names the number cancelled ----------
s, j = call("delete", f"/api/payments/{PID}", json={})
check("Remove answers with the number it cancelled", s == 200 and j.get("cancelled") == NO, f"{s} {j}")
check("...which stays on record, cancelled", q("SELECT cancelled_at FROM voucher_numbers WHERE voucher_no = ?", (NO,))[0]["cancelled_at"])

# ---------- 4. the page ----------
JS = app_source()
form = re.search(r"^function pdForm\(p, ro\) \{.*?^\}$", JS, re.S | re.M).group(0)
check("the dialog's Details have Description, Type and Due date",
      all(f'id="{x}"' in form for x in ("pf-desc", "pf-cat", "pf-due")))
vals = re.search(r"^function payFormValues\(\) \{.*?^\}$", JS, re.S | re.M).group(0)
check("...and Save sends them", all(k in vals for k in ("description:", "category:", "due_date:")))
check("...each counted as unsaved when changed", re.search(r'PAY_INPUTS = \{ description: "pf-desc", category: "pf-cat", due_date: "pf-due"', JS))
rm = re.search(r'if \(t\.id === "deletePayment"\) \{.*?return afterSaved\(render\);', JS, re.S).group(0)
check("Remove asks first, naming the number cancelled for good and the account lines",
      "await ask(" in rm and "is cancelled and never given again" in rm and "account lines go too" in rm and "Click again" not in rm)
check("...and its message names the cancelled number", "r.cancelled" in rm)
# What the question says, run with Node: bank lines and SQL vouchers only when the payment has them (vouchers only for
# a company kept in SQL), never a sentence untrue for the payment removed.
part = re.search(r"const p = payOf\(state\.openPayment\).*?\.join\(\"\\n\"\);", rm, re.S).group(0)
harness = tmp / "remove_ask.js"
harness.write_text(f"""
const cases = [
  [{{ voucher_no: null, bank_lines: [], sql_entries: [] }}, false],
  [{{ voucher_no: "PV-2026-10-001", bank_lines: [], sql_entries: [] }}, true],
  [{{ voucher_no: null, bank_lines: [{{}}], sql_entries: [{{}}] }}, false],
  [{{ voucher_no: null, bank_lines: [{{}}, {{}}], sql_entries: [{{}}] }}, true],
  [{{ voucher_no: null, bank_lines: [], sql_entries: [{{}}] }}, true],
  [{{ voucher_no: "PV-2026-10-002", bank_lines: [], sql_entries: [], entry: {{ lines: [{{}}, {{}}] }} }}, true],
];
console.log(JSON.stringify(cases.map(([pay, co]) => {{
  const payOf = () => pay, state = {{ openPayment: 1, data: {{ entity: {{ uses_sql: co }} }} }};
  {part}
  return gone;
}})));
""", encoding="utf-8")
out = subprocess.run([shutil.which("node"), str(harness)], capture_output=True, text=True, encoding="utf-8")
check("the Remove question runs in Node", out.returncode == 0, out.stderr[-600:])
said = json.loads(out.stdout)
check("...with no bank line or SQL voucher, it names none", "bank line" not in said[0] and "SQL" not in said[0]
      and "bank line" not in said[1] and "SQL voucher" not in said[1], said)
check("...a company not kept in SQL never hears of SQL vouchers", said[2] == "Its bank line is left to explain again.", said)
check("...a payment with both names both", said[3].endswith("Its bank lines and SQL voucher are left to explain or link again."), said)
check("...one with a voucher only names it", said[4].endswith("Its SQL voucher is left to link again."), said)
check("...account lines are named only when the payment has them", "account lines" not in said[1]
      and said[5].endswith("Its account lines go too."), said)
due = re.search(r'<input id="pf-due"[^\n]*', form).group(0)
check("the Due date points at its hint only when the hint is drawn",
      'aria-describedby="pd-due-hint"${off}' not in due and 'e.uses_sql && p.voucher_no ? ` aria-describedby="pd-due-hint"`' in due, due)
print("All payment Details and Remove checks passed.")
