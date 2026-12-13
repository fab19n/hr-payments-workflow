"""Apply selected on the bank statement review (review R7), on made-up records only.

Two like bank lines of 100 were each offered the same RM 100 payment, both were chosen on the page, and Apply selected
linked and confirmed both against it, so the month differed from the bank by 100. Now:
1. Apply selected refuses linking one payment to bank lines that add up to more than its amount, and keeps nothing.
2. One of the lines alone is linked as before; the other can't then be added to the same payment.
3. A payment of 200 paid in two lines of 100 still takes both at once.
4. The page chooses a payment for a second line only while its amount still covers it: of the two like lines only the
   best-matching one (the earlier, when they score the same) has it chosen; for the 200 payment both lines have it.
5. The lines count with their sign, as the payment counts them: a 100 payment paid, returned by the bank and paid again
   (-100, +100, -100) nets 100 and takes all three lines. A payment already linked to a line is refused for another
   with advice that fits: choose another payment for this line, or unlink the other first.

The page's rvPreChoose is run with Node on the rows the server returns.

Run: .venv\\Scripts\\python -m synthetic_tests.recon_apply_overlink_test
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-recon-overlink-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from synthetic_tests.appsource import app_source  # noqa: E402
from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXO", "name": "Example Overlink Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Ops", "bank": "Example Bank", "number": "000-321"}]},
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
EID = q("SELECT id FROM entities WHERE code = 'EXO'")[0]["id"]
AID = q("SELECT id FROM accounts WHERE entity_id = ?", (EID,))[0]["id"]
M = "2026-10"

con = db.connect()
con.arm("user", "test: made-up statement lines and payments")
con.execute("UPDATE entities SET uses_sql = 0 WHERE id = ?", (EID,))


def pay(desc, amount, due):
    return con.execute("""INSERT INTO payments (entity_id, month, account_id, category, description, amount, due_date, direction, created_at)
                          VALUES (?, ?, ?, 'other', ?, ?, ?, 'out', ?)""", (EID, M, AID, desc, amount, due, db.now())).lastrowid


P_FEE = pay("Made-up courier fee", 100, "2026-10-10")
P_RENT = pay("Hall hire Lorem", 200, "2026-10-20")
sid = con.execute("INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok) VALUES (?, ?, 1000, 600, ?, 1)",
                  (AID, M, db.now())).lastrowid
for no, day, desc, bal in ((1, "2026-10-10", "MADE-UP COURIER FEE", 900), (2, "2026-10-11", "MADE-UP COURIER FEE", 800),
                           (3, "2026-10-20", "HALL HIRE LOREM", 700), (4, "2026-10-20", "HALL HIRE LOREM", 600)):
    con.execute("""INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status)
                   VALUES (?, ?, ?, ?, -100, ?, 'unmatched')""", (sid, no, day, desc, bal))
P_BACK = pay("Made-up parcel fee", 100, "2026-10-14")
for no, day, desc, amt, bal in ((5, "2026-10-14", "MADE-UP PARCEL FEE", -100, 500), (6, "2026-10-15", "RETURNED MADE-UP PARCEL FEE", 100, 600),
                                (7, "2026-10-16", "MADE-UP PARCEL FEE", -100, 500)):
    con.execute("""INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status)
                   VALUES (?, ?, ?, ?, ?, ?, 'unmatched')""", (sid, no, day, desc, amt, bal))
con.commit()
con.close()
LID = {r["line_no"]: r["id"] for r in q("SELECT id, line_no FROM statement_lines WHERE statement_id = ?", (sid,))}


def review():
    r = c.get(BASE + f"/api/recon/review?entity_id={EID}&statement_id={sid}", headers=H)
    assert r.status_code == 200, r.data[:300]
    return r.get_json()


def apply(rows):
    r = c.post(BASE + "/api/recon/apply", headers=H, json={"entity_id": EID, "statement_id": sid, "checked": True, "rows": rows})
    return r.status_code, r.get_json()


def row(no, pid):
    return {"line_id": LID[no], "payment_id": pid, "keep_date": True}


def linked(no):
    return q("SELECT payment_id, confirmed_at FROM statement_lines WHERE id = ?", (LID[no],))[0]


# ---------- 4 (first, while every line is open): what the page chooses ----------
d = review()
first = {l["line_no"]: (l["suggestions"][0]["payment_id"] if l["suggestions"] else None) for l in d["lines"]}
check("the server offers the courier fee first for both like lines", first[1] == P_FEE and first[2] == P_FEE, first)
APP_JS = app_source()
m = re.search(r"^function rvPreChoose\(V\) \{.*?^\}$", APP_JS, re.S | re.M)
check("the page has rvPreChoose", m is not None)
node = shutil.which("node")
check("Node is installed", node is not None)
f = tmp / "prechoose.js"
f.write_text(m.group(0) + f"""
const d = {json.dumps(d)};
const V = {{ d, choice: {{}} }};
rvPreChoose(V);
const no = Object.fromEntries(d.lines.map(l => [l.id, l.line_no]));
console.log(JSON.stringify(Object.fromEntries(Object.entries(V.choice).map(([k, v]) => [no[k], v]))));
""", encoding="utf-8")
out = subprocess.run([node, str(f)], capture_output=True, text=True, encoding="utf-8")
check("the page's code runs in Node", out.returncode == 0, out.stderr[-800:])
chosen = json.loads(out.stdout)
check("only one of the two like lines has the 100 payment chosen", chosen.get("1") == f"p:{P_FEE}" and "2" not in chosen, chosen)
check("both rent lines have the 200 payment chosen, as it covers both",
      chosen.get("3") == f"p:{P_RENT}" and chosen.get("4") == f"p:{P_RENT}", chosen)

# ---------- 1. both like lines to the 100 payment: refused, nothing kept ----------
s, j = apply([row(1, P_FEE), row(2, P_FEE)])
check("Apply selected refuses one 100 payment for two lines of 100", s == 400 and "more than its amount" in (j or {}).get("error", ""), f"{s} {j}")
check("nothing was linked or confirmed", linked(1) == {"payment_id": None, "confirmed_at": None} and linked(2)["payment_id"] is None,
      (linked(1), linked(2)))

# ---------- 2. one line alone is linked; the other can't be added to it then ----------
s, j = apply([row(1, P_FEE)])
check("one line alone is linked and confirmed", s == 200 and linked(1)["payment_id"] == P_FEE and linked(1)["confirmed_at"], f"{s} {j}")
s, j = apply([row(2, P_FEE)])
check("the other line can't then be added to the payment it already covers",
      s == 400 and "already linked to 1 other line" in (j or {}).get("error", ""), f"{s} {j}")
check("the advice fits a payment already linked: another payment for this line, or unlink the other first",
      "Choose another payment, or none, for this line (or unlink the other line first)" in j["error"]
      and "Choose it for one line only" not in j["error"], j)
check("the payment keeps its amount", q("SELECT amount FROM payments WHERE id = ?", (P_FEE,))[0]["amount"] == 100)

# ---------- 3. a 200 payment paid in two lines of 100 ----------
s, j = apply([row(3, P_RENT), row(4, P_RENT)])
check("a 200 payment takes its two lines of 100 at once", s == 200 and j.get("linked") == 2, f"{s} {j}")

# ---------- 5. paid, returned by the bank, paid again: the lines net its amount ----------
s, j = apply([row(5, P_BACK), row(6, P_BACK), row(7, P_BACK)])
check("a payment returned and paid again takes all three lines, as they net its amount", s == 200 and j.get("linked") == 3, f"{s} {j}")
check("all three lines are linked to it", all(linked(n)["payment_id"] == P_BACK for n in (5, 6, 7)))
print("All Apply selected checks passed.")
