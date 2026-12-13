r"""A budget line set up with no amount counts its payment's amount once the payment has one (review R4), on made-up
records only.

A bill whose amount isn't known on the 20th is added with no amount; the budget is set up, so its line has no amount
either. The payment then gets 700.00. Before the fix the line still counted nothing, so Still to pay and the funds to
request were 700.00 short and nothing said so. Now the line counts what its payment still has to pay, and the page's
data, the page and the Excel say which lines are counted that way.

Run: .venv\Scripts\python -m synthetic_tests.budget_blank_line_test
"""
import io
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-blank-line-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from openpyxl import load_workbook  # noqa: E402

from hrp import budgetexcel, config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_source  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
config.SETTINGS.pop("backup_dir", None)

(tmp / "seed.json").write_text(json.dumps({"entities": [{"code": "EXB", "name": "Example Birch Sdn Bhd",
    "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-902"}]}]}), encoding="utf-8")


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    print(f"PASS {name}")


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
with db.connect() as con:
    EID = con.execute("SELECT id FROM entities WHERE code = 'EXB'").fetchone()[0]
M = date.today().strftime("%Y-%m")


def call(method, path, **kw):
    r = getattr(c, method)(BASE + path, headers=H, **kw)
    assert r.status_code == 200, (path, r.status_code, r.data[:400])
    return r.get_json()


pid = call("post", "/api/payments", json={"entity_id": EID, "month": M, "description": "Example water bill", "category": "utility",
                                          "due_date": f"{M}-25"})["id"]
call("post", "/api/budget/setup", json={"entity_id": EID, "month": M})
call("post", "/api/budget/header", json={"entity_id": EID, "month": M, "balance": 1000, "as_at": f"{M}-01"})
b = call("get", f"/api/budget?entity={EID}&month={M}&as_at={M}-01")
ln = next(x for x in b["lines"] if x["payment_id"] == pid)
check("set up with no amount, the line has none and counts nothing yet", ln["amount"] is None and ln["to_pay"] is None
      and not ln["from_payment"] and b["totals"].get("MYR", 0) == 0, (ln, b["totals"]))

call("patch", f"/api/payments/{pid}", json={"amount": 700})
b = call("get", f"/api/budget?entity={EID}&month={M}&as_at={M}-01")
ln = next(x for x in b["lines"] if x["payment_id"] == pid)
check("the line keeps its blank amount", ln["amount"] is None, ln)
check("once its payment has 700.00, the line counts 700.00 still to pay", ln["to_pay"] == 700 and b["totals"]["MYR"] == 700,
      (ln["to_pay"], b["totals"]))
check("the funds to request count it: 700.00 to pay against 1,000.00 leaves nothing to ask for",
      b["funds_to_request"] == 0 and b["balance"] == 1000, (b["funds_to_request"], b["balance"]))
check("the line is marked as counted at its payment's amount, and listed", ln["from_payment"] and b["from_payment"] == [ln["id"]], b.get("from_payment"))

call("post", "/api/budget/header", json={"entity_id": EID, "month": M, "balance": 500, "as_at": f"{M}-01"})
b = call("get", f"/api/budget?entity={EID}&month={M}&as_at={M}-01")
check("with 500.00 in the bank, 200.00 is to request (it was 0 before the fix)", b["funds_to_request"] == 200, b["funds_to_request"])

r = c.get(BASE + f"/api/export/budget.xlsx?entity={EID}&month={M}&as_at={M}-01", headers=H)
check("the budget Excel opens", r.status_code == 200, r.status_code)
cells = [v for ws in load_workbook(io.BytesIO(r.data)) for row in ws.iter_rows(values_only=True) for v in row if v is not None]
check("the Excel counts 700.00 for the line, not No amount set", 700 in cells and budgetexcel.NO_AMOUNT not in cells, cells)
check("and says the line is counted at its payment's amount",
      any(isinstance(v, str) and v.startswith("Example water bill") and budgetexcel.FROM_PAYMENT.strip() in v for v in cells), cells)

src = app_source()
check("the page names the lines counted at their payment's amount", "x.from_payment" in src and "bud-frompay" in src
      and "No amount on this line: counted at what its payment still has to pay" in src)

# Paid in full: the line counts nothing more, as any other.
call("patch", f"/api/payments/{pid}", json={"paid_date": f"{M}-01"})
b = call("get", f"/api/budget?entity={EID}&month={M}&as_at={M}-01")
ln = next(x for x in b["lines"] if x["payment_id"] == pid)
check("once paid by the balance date, the line has nothing left to pay", ln["to_pay"] == 0 and b["totals"].get("MYR", 0) == 0, (ln, b["totals"]))

print("all checks passed")
