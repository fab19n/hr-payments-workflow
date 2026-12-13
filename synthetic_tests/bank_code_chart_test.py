"""A bank account's account code checked against the chart of accounts (review R15), on made-up records only.

A typo such as 301-001 for 310-001 was saved in Setup › Bank accounts with no word, and every payment booked after got
its bank's line on a code the books don't have. Now:
1. Setup refuses a bank account code the company's chart doesn't have, naming it, when changing one or adding one; the
   code in the chart is kept; a code named by an opening balance SQL gave is taken, as for a statutory account.
2. A company with no chart keeps the code as typed; another field saved on an account whose code was kept before is
   not refused for it.
3. A payment whose bank's line is on a code the chart doesn't have says so in the dialog (acctlines.view's notes, the
   chart the page reads names the code, and the page's own note while choosing Booked to).
4. Putting back a deleted bank account whose code the chart doesn't have is refused the same way, and Show deleted says
   why (review R15 follow-up); once the chart has the code, it is put back.

Run: .venv\\Scripts\\python -m synthetic_tests.bank_code_chart_test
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

tmp = Path(tempfile.mkdtemp(prefix="hrp-bank-code-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from synthetic_tests.appsource import app_source  # noqa: E402
from hrp import acctlines, config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXB", "name": "Example Bankcode Sdn Bhd", "uses_sql": True, "accounts": [{"label": "Ops", "bank": "Example Bank", "number": "000-901"}]},
    {"code": "EXN", "name": "Example Nochart Sdn Bhd", "uses_sql": True, "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-902"}]},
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


def run(sql, args=()):
    con = db.connect()
    con.arm("user", "test: made-up chart")
    con.execute(sql, args)
    con.commit()
    con.close()


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
EID = q("SELECT id FROM entities WHERE code = 'EXB'")[0]["id"]
NID = q("SELECT id FROM entities WHERE code = 'EXN'")[0]["id"]
AID = q("SELECT id FROM accounts WHERE entity_id = ?", (EID,))[0]["id"]
NAID = q("SELECT id FROM accounts WHERE entity_id = ?", (NID,))[0]["id"]
for code, name in (("310-001", "Made-up Bank Ops"), ("610-01", "Made-up Rent")):
    run("INSERT INTO gl_accounts (entity_id, code, name, active) VALUES (?, ?, ?, 1)", (EID, code, name))
code_of = lambda aid: q("SELECT gl_code FROM accounts WHERE id = ?", (aid,))[0]["gl_code"]  # noqa: E731

# ---------- 1. Setup refuses a code the chart doesn't have ----------
r = c.patch(f"{BASE}/api/setup/accounts/{AID}", headers=H, json={"fields": {"gl_code": "301-001"}})
check("a code the chart doesn't have is refused", r.status_code == 400, r.data[:300])
err = r.get_json().get("error", "")
check("in a plain sentence naming the code", "chart of accounts has no account 301-001" in err and "Setup › Chart of accounts" in err, err)
check("and nothing is stored", code_of(AID) is None, code_of(AID))
r = c.patch(f"{BASE}/api/setup/accounts/{AID}", headers=H, json={"fields": {"gl_code": "310-001"}})
check("the code in the chart is kept", r.status_code == 200 and code_of(AID) == "310-001", (r.status_code, code_of(AID)))
r = c.post(f"{BASE}/api/setup/accounts", headers=H, json={"entity_id": EID, "fields": {
    "label": "Spare", "bank": "Example Bank", "number": "000-903", "currency": "MYR", "gl_code": "399-999"}})
check("a bank account added with such a code is refused too", r.status_code == 400 and "399-999" in r.get_json().get("error", ""), r.data[:300])
check("and not added", not q("SELECT 1 FROM accounts WHERE label = 'Spare'"))
check("the records have SQL's opening balances to read", bool(q("SELECT name FROM sqlite_master WHERE name = 'ledger_openings'")))
run("UPDATE entities SET uses_sql = 0 WHERE id = ?", (EID,))  # an opening kept here, as one SQL gave would be
run("""INSERT INTO ledger_openings (entity_id, account_code, account_name, as_of, dr_sen, source, set_at)
       VALUES (?, '320-002', 'Made-up Bank Two', '2026-01-01', 100, 'here', ?)""", (EID, db.now()))
run("UPDATE entities SET uses_sql = 1 WHERE id = ?", (EID,))
r = c.patch(f"{BASE}/api/setup/accounts/{AID}", headers=H, json={"fields": {"gl_code": "320-002"}})
check("a code an opening balance names is taken, as for a statutory account", r.status_code == 200 and code_of(AID) == "320-002",
      (r.status_code, r.data[:300]))

# ---------- 2. no chart, and a code kept from before ----------
r = c.patch(f"{BASE}/api/setup/accounts/{NAID}", headers=H, json={"fields": {"gl_code": "123-456"}})
check("a company with no chart keeps the code as typed", r.status_code == 200 and code_of(NAID) == "123-456", (r.status_code, code_of(NAID)))
run("UPDATE accounts SET gl_code = '301-001' WHERE id = ?", (AID,))  # a typo saved before the check
r = c.patch(f"{BASE}/api/setup/accounts/{AID}", headers=H, json={"fields": {"bank": "Example Bank Two"}})
check("another field saved on an account whose code was kept before is not refused for it", r.status_code == 200, r.data[:300])
r = c.patch(f"{BASE}/api/setup/accounts/{AID}", headers=H, json={"fields": {"gl_code": "301-001", "bank": "Example Bank Three"}})
check("nor when the same code is sent back unchanged", r.status_code == 200, r.data[:300])

# ---------- 3. the dialog says the bank's line is on a code the chart doesn't have ----------
r = c.post(f"{BASE}/api/payments", headers=H, json={"entity_id": EID, "month": "2026-11", "description": "Made-up hall hire", "category": "other",
                                                  "direction": "out", "due_date": "2026-11-15", "amount": 900, "account_id": AID,
                                                  "entry": {"mode": "booked", "account": "610-01"}})
check("a payment booked to the chart's account is added", r.status_code == 200, r.data[:300])
pid = r.get_json()["id"]
con = db.connect()
v = acctlines.view(con, dict(con.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()))
con.close()
bank_line = next(x for x in v["lines"] if x["role"] == "bank")
check("its bank's line is on the code kept (nothing changes it)", bank_line["code"] == "301-001", bank_line)
said = [n for n in v["notes"] if n["kind"] == "bank_not_in_chart"]
check("the dialog's notes say the bank's line is on a code the chart doesn't have",
      len(said) == 1 and "301-001" in said[0]["text"] and "isn't in the chart of accounts" in said[0]["text"]
      and "Setup › Bank accounts" in said[0]["text"], v["notes"])
run("UPDATE accounts SET gl_code = '310-001' WHERE id = ?", (AID,))
r = c.post(f"{BASE}/api/payments", headers=H, json={"entity_id": EID, "month": "2026-11", "description": "Made-up hall hire two", "category": "other",
                                                  "direction": "out", "due_date": "2026-11-16", "amount": 400, "account_id": AID,
                                                  "entry": {"mode": "booked", "account": "610-01"}})
con = db.connect()
v2 = acctlines.view(con, dict(con.execute("SELECT * FROM payments WHERE id = ?", (r.get_json()["id"],)).fetchone()))
con.close()
check("a bank's line on a code in the chart has no such note", not [n for n in v2["notes"] if n["kind"] == "bank_not_in_chart"], v2["notes"])
run("UPDATE accounts SET gl_code = '301-001' WHERE id = ?", (AID,))
ch = c.get(f"{BASE}/api/entry/chart?entity={EID}", headers=H).get_json()
check("the chart the page reads names the bank code it doesn't have", ch.get("off_chart") == ["301-001"], ch)
chn = c.get(f"{BASE}/api/entry/chart?entity={NID}", headers=H).get_json()
check("for a company with no chart, none", chn.get("off_chart") == [], chn)

# The page's own note, while Booked to is chosen: enSum run in Node with the chart above.
APP = app_source()
grab = lambda pat: re.search(pat, APP, re.S | re.M).group(0)  # noqa: E731
src = "\n".join([grab(r"^const enCode = .*?;$"), grab(r"^const enName = .*?;$"), grab(r"^const enShow = .*?;$"), grab(r"^function enTwo\(.*?^\}$"),
                 grab(r"^const enMoney = .*?;$"), grab(r"^function enStale\(C\) \{.*?^\}$"), grab(r"^function enMoved\(C\) \{.*?^\}$"), grab(r"^function enSum\(C\) \{.*?^\}$"), grab(r"^function enNote\(.*?^\}$")])
probe = tmp / "page.js"
probe.write_text(f"""
const state = {{ meta: {{ entities: [] }} }}, esc = s => String(s), icon = () => "", addrOf = () => "#/setup", enDirty = () => false;
const money = (n, cur) => "RM " + Number(n).toFixed(2);
const enCharts = {{ {EID}: {json.dumps(ch)} }};
{src}
const C = (code) => ({{ k: "np", eid: {EID}, D: {{ mode: "booked", account: "610-01", description: "" }}, cur: "MYR", amount: 900, dir: "out",
  payDesc: "Made-up hall hire", bank: {{ account_id: {AID}, label: "Ops", code }} }});
console.log(JSON.stringify({{ off: enSum(C("301-001")), on: enSum(C("310-001")) }}));
""", encoding="utf-8")
node = shutil.which("node")
check("Node.js is there to run the page", node is not None)
out = subprocess.run([node, str(probe)], capture_output=True, text=True, encoding="utf-8")
check("the page's code runs in Node", out.returncode == 0, out.stderr[-800:])
page = json.loads(out.stdout)
check("the page says Ops's code 301-001 isn't in the chart, with the way to Setup › Bank accounts",
      "Ops&#39;s account code 301-001 isn" in page["off"].replace("'", "&#39;") and "Setup › Bank accounts" in page["off"], page["off"][-500:])
check("and nothing of the kind for a code in the chart", "isn't in the chart" not in page["on"], page["on"][-500:])

# ---------- 4. putting back a deleted bank account checks its code too ----------
r = c.post(f"{BASE}/api/setup/accounts", headers=H, json={"entity_id": EID, "fields": {
    "label": "Spare", "bank": "Example Bank", "number": "000-904", "currency": "MYR", "gl_code": "310-001"}})
check("a spare bank account is added on a code in the chart", r.status_code == 200, r.data[:300])
SPARE = r.get_json()["id"]
run("UPDATE accounts SET gl_code = '301-777' WHERE id = ?", (SPARE,))  # a typo saved before the check
r = c.delete(f"{BASE}/api/setup/accounts/{SPARE}", headers=H, json={"reason": "test: delete the spare"})
check("it is deleted", r.status_code == 200 and not q("SELECT 1 FROM accounts WHERE id = ?", (SPARE,)), r.data[:300])
row = q("SELECT id FROM audit_row WHERE tbl = 'accounts' AND row_key = ? AND op = 'delete' ORDER BY id DESC LIMIT 1", (str(SPARE),))[0]["id"]
r = c.post(f"{BASE}/api/setup/restore/{row}", headers=H, json={"reason": "test: put it back"})
err = (r.get_json() or {}).get("error", "")
check("putting it back with a code the chart doesn't have is refused, naming the code",
      r.status_code in (400, 409) and "chart of accounts has no account 301-777" in err, (r.status_code, err))
check("and it isn't put back", not q("SELECT 1 FROM accounts WHERE id = ?", (SPARE,)))
listed = c.get(f"{BASE}/api/setup/restore?kind=accounts&entity={EID}", headers=H).get_json()["rows"]
check("Show deleted says why it can't be put back", any(x["row_id"] == row and "301-777" in (x["problem"] or "") for x in listed), listed)
run("INSERT INTO gl_accounts (entity_id, code, name, active) VALUES (?, '301-777', 'Made-up Bank Spare', 1)", (EID,))
r = c.post(f"{BASE}/api/setup/restore/{row}", headers=H, json={"reason": "test: put it back"})
check("once the chart has the code, it is put back", r.status_code == 200 and code_of(SPARE) == "301-777", r.data[:300])
print("All checks passed.")
