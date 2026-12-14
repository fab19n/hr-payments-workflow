"""History's words for a budget line changed or removed (review R34), on made-up records only, through the real routes:
  - a line changed names each field that changed with its before and after: "amount RM 1,200.00 to RM 1,350.00",
    "description 'A' to 'B'", "no amount" when blank; a field sent with the value it had is left out, and a line sent
    back as it was writes nothing and no History entry;
  - a line removed names its month, its description and its amount ("no amount" when blank);
  - several lines removed at once name each one, up to ten, then "and N more".

Run: .venv\\Scripts\\python -m synthetic_tests.budget_history_words_test
"""
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-history-words-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8767}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QHW", "name": "Quillmere Heath Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Heath daily", "bank": "Sample Bank", "number": "000-772"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def j(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    out = r.get_json(silent=True) or {}
    assert r.status_code == 200, (method, path, r.status_code, out)
    return out


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


def last_history():
    return q("SELECT what FROM activity ORDER BY id DESC LIMIT 1")[0]["what"]


EID = j("get", "/api/meta")["entities"][0]["id"]
M = db.current_cycle()
LABEL = db.month_label(M)
j("post", "/api/months/open", json={"entity_id": EID, "month": M})
j("post", "/api/budget/setup", json={"entity_id": EID, "month": M})


def add_line(desc, amount):
    j("post", "/api/budget/lines", json={"entity_id": EID, "month": M, "description": desc, "amount": amount, "currency": "MYR"})
    return q("SELECT id FROM budget_lines WHERE entity_id = ? AND month = ? AND description = ?", (EID, M, desc))[-1]["id"]


lid = add_line("Made-up lamp oil", 1200)
j("patch", f"/api/budget/lines/{lid}", json={"amount": 1350})
h = last_history()
check("an amount changed names the line, the amount before and after", "Made-up lamp oil" in h and "amount RM 1,200.00 to RM 1,350.00" in h, h)

j("patch", f"/api/budget/lines/{lid}", json={"description": "Made-up lamp wick", "amount": 1350})
h = last_history()
check("a description changed says 'A' to 'B', and the amount sent unchanged is left out",
      "description 'Made-up lamp oil' to 'Made-up lamp wick'" in h and "amount" not in h, h)

n_activity = q("SELECT COUNT(*) AS n FROM activity")[0]["n"]
n_rows = q("SELECT COUNT(*) AS n FROM audit_row WHERE tbl = 'budget_lines'")[0]["n"]
j("patch", f"/api/budget/lines/{lid}", json={"description": "Made-up lamp wick", "amount": 1350})
check("a line sent back as it was writes no History entry", q("SELECT COUNT(*) AS n FROM activity")[0]["n"] == n_activity,
      last_history())
check("...and changes nothing in the trail", q("SELECT COUNT(*) AS n FROM audit_row WHERE tbl = 'budget_lines'")[0]["n"] == n_rows)

j("patch", f"/api/budget/lines/{lid}", json={"amount": ""})
h = last_history()
check("an amount cleared says 'no amount'", "amount RM 1,350.00 to no amount" in h, h)

j("patch", f"/api/budget/lines/{lid}", json={"details": "from the made-up shop"})
h = last_history()
check("details added say none to the words", "details none to 'from the made-up shop'" in h, h)

j("post", "/api/budget/lines/delete", json={"ids": [lid]})
h = last_history()
check("a line removed names its month, its description and 'no amount'",
      "removed 1 line" in h and LABEL in h and "'Made-up lamp wick'" in h and "no amount" in h, h)

lid = add_line("Made-up hay", 75.5)
j("delete", f"/api/budget/lines/{lid}")
h = last_history()
check("a line removed with its own Delete names its amount", LABEL in h and "'Made-up hay'" in h and "RM 75.50" in h, h)

ids = [add_line(f"Made-up crate {i:02d}", 100 + i) for i in range(12)]
j("post", "/api/budget/lines/delete", json={"ids": ids})
h = last_history()
check("twelve lines removed at once name ten of them, then 'and 2 more'",
      "removed 12 lines" in h and "'Made-up crate 00'" in h and "'Made-up crate 09'" in h and "RM 109.00" in h
      and "Made-up crate 10" not in h and h.endswith("and 2 more"), h)

print()
if failures:
    print(f"{len(failures)} FAILED")
    raise SystemExit(1)
print("All passed.")
