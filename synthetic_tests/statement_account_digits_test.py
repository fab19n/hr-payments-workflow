"""Statement import (review R9): an account number in Setup is compared with the statement's by its digits only, so
"5140-1234-5678" or "5140 1234 5678" takes its own statement, and another account's statement is still refused.
Made-up companies, accounts and figures only; the PDF reader is stood in for, as in events_test.

Run: .venv\\Scripts\\python -m synthetic_tests.statement_account_digits_test
"""
import io
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-stmt-digits-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
import hrp.app as hrp_app  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXH", "name": "Example Hyphen Sdn Bhd", "uses_sql": False, "accounts": [
        {"label": "Main", "bank": "Example Bank", "number": "5140-1234-5678"},
        {"label": "Spare", "bank": "Example Bank", "number": "5140 1234 9999"}]},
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
accts = {a["label"]: a["id"] for a in q("SELECT a.id, a.label FROM accounts a JOIN entities e ON e.id = a.entity_id WHERE e.code = 'EXH'")}


def upload(acct_id, number, date):
    info = {"account_number": number, "statement_date": date, "opening": 1000.0, "closing": 900.0,
            "total_debits": 100.0, "total_credits": 0.0, "check_ok": True,
            "lines": [{"date": date, "description": "EXAMPLE TRANSFER", "amount": -100.0, "balance": 900.0}]}
    hrp_app.statements.parse_maybank = lambda data: json.loads(json.dumps(info))
    r = c.post(BASE + "/api/statements", headers=H, content_type="multipart/form-data",
               data={"file": (io.BytesIO(b"%PDF-1.4 made-up"), "made-up.pdf"), "account_id": str(acct_id)})
    return r.status_code, r.get_json()


keep = hrp_app.statements.parse_maybank
try:
    s, j = upload(accts["Main"], "514012345678", "2026-10-31")
    check("an account kept with hyphens takes its own statement", s == 200, f"{s} {j}")
    s, j = upload(accts["Spare"], "514012349999", "2026-10-31")
    check("an account kept with spaces takes its own statement", s == 200, f"{s} {j}")
    s, j = upload(accts["Main"], "514012349999", "2026-11-30")
    check("another account's statement is still refused", s == 400 and "not Main" in (j or {}).get("error", ""), f"{s} {j}")
    check("the number in Setup is left as it was typed",
          q("SELECT number FROM accounts WHERE id = ?", (accts["Main"],))[0]["number"] == "5140-1234-5678")
finally:
    hrp_app.statements.parse_maybank = keep
print("All statement account-number checks passed.")
