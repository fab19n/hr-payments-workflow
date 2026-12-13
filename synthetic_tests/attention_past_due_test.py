"""Needs attention counts every payment past its due date (review R12), on made-up records only.

Until now the Overview's Needs attention strip counted a payment past due only when its word was red (not on the
statement imported, past the legal deadline): a bill past its due date still waiting for its statement, or for SQL's
record, was left out, so the strip said "Nothing needs attention" right above Due and overdue's "1 overdue". Checked here:
  - a Kept here company's bill past due, waiting for its statement: counted as Past due, as Due and overdue counts it;
  - a Kept in SQL company's bill past due, waiting for SQL's record: counted too;
  - a bill not due yet, a bill due today and a bill paid are not counted;
  - a payment past due in another open month is counted apart, as Past due in other months, with that month, whatever
    month is on show (a filed month on show too); one in a filed month is not;
  - the strip gives counts only, never an amount; the page's counter and its mark know the new words.

Run: .venv\\Scripts\\python -m synthetic_tests.attention_past_due_test
"""
import json
import os
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-attention-past-due-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db, overview as ov  # noqa: E402
from hrp.app import app  # noqa: E402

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
        print("     " + str(detail)[:900])


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def j(method, path, expect=200, **kw):
    r = getattr(c, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:500])
    return r.get_json()


meta = j("get", "/api/meta")
ents = {e["code"]: e for e in meta["entities"]}
QZA, KHB = ents["QZA"]["id"], ents["KHB"]["id"]
ACCT = {QZA: ents["QZA"]["accounts"][0]["id"], KHB: ents["KHB"]["accounts"][0]["id"]}
M = db.current_cycle()
y, m = map(int, M.split("-"))
PREV = f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"
PREV2 = f"{y - 1}-{m + 10:02d}" if m <= 2 else f"{y}-{m - 2:02d}"
day = lambda d, mm=M: f"{mm}-{d:02d}"
TODAY = date.fromisoformat(day(16))
for eid in (QZA, KHB):
    for mm in (PREV2, PREV, M):
        j("post", "/api/months/open", json={"entity_id": eid, "month": mm})


def pay(eid, desc, amount, due, mm=M, paid=None):
    return j("post", "/api/payments", json={"entity_id": eid, "month": mm, "description": desc, "category": "utility",
                                            "amount": amount, "account_id": ACCT[eid], "due_date": due,
                                            "paid_date": paid})["id"]


# Clear the months of whatever the recurring payments put in them, so only the payments below count.
con = db.connect()
con.arm("user", "test: start from empty months")
con.execute("DELETE FROM payments")
con.commit()
con.disarm()
con.close()

late_k = pay(KHB, "Courier bill - sample", 77.77, day(4))
pay(KHB, "Water bill - sample", 21.13, day(20))                       # not due yet
pay(KHB, "Phone bill - sample", 33.31, day(16))                       # due today
pay(KHB, "Paper bill - sample", 12.12, day(3), paid=day(3))           # paid
late_q = pay(QZA, "Hosting bill - sample", 45.45, day(5))

con = db.connect()
E = lambda i: con.execute("SELECT * FROM entities WHERE id = ?", (i,)).fetchone()
P = lambda i: con.execute("SELECT * FROM payments WHERE id = ?", (i,)).fetchone()
fk = db.payment_flag(con, E(KHB), P(late_k), TODAY.isoformat())
fq = db.payment_flag(con, E(QZA), P(late_q), TODAY.isoformat())
check("the setting: the Kept here bill waits for its statement, the SQL one for SQL's record (neither red)",
      fk["code"] == "waiting_statement" and fq["code"] == "waiting_sql" and fk["tone"] != "bad" and fq["tone"] != "bad", (fk, fq))

a = ov.attention(con, E(KHB), M, TODAY)
d = ov.due(con, E(KHB), M, TODAY)
check("Kept here: the bill waiting for its statement is counted as Past due, as Due and overdue counts it",
      a["past_due"] == 1 and d["overdue"]["n"] == 1, (a, d["overdue"]))
check("...the bills not due yet, due today and paid are not", a["past_due"] == 1)
a = ov.attention(con, E(QZA), M, TODAY)
check("Kept in SQL: the bill waiting for SQL's record is counted as Past due", a["past_due"] == 1, a)
check("nothing in other months yet", a["past_due_other"] == 0 and a["past_due_other_month"] is None, a)
con.close()

# ---- other months ----
old = pay(KHB, "Cleaning bill - sample", 64.64, day(10, PREV2), mm=PREV2)
pay(KHB, "Rent - sample", 90.09, day(11, PREV), mm=PREV)
con = db.connect()
a = ov.attention(con, E(KHB), M, TODAY)
check("payments past due in other open months are counted apart, with the oldest month",
      a["past_due"] == 1 and a["past_due_other"] == 2 and a["past_due_other_month"] == PREV2, a)
a = ov.attention(con, E(KHB), PREV, TODAY)
check("with an earlier month on show, this month's and the oldest month's are the other months'",
      a["past_due"] == 1 and a["past_due_other"] == 2 and a["past_due_other_month"] == PREV2, a)
con.close()

con = db.connect()
con.arm("user", "test: file the oldest month")
con.execute("UPDATE months SET closed_at = ? WHERE entity_id = ? AND month = ?", (db.now(), KHB, PREV2))
con.commit()
con.disarm()
a = ov.attention(con, E(KHB), M, TODAY)
check("a payment in a filed month is not counted", a["past_due_other"] == 1 and a["past_due_other_month"] == PREV, a)
a = ov.attention(con, E(KHB), PREV2, TODAY)
check("a filed month on show counts nothing of its own, but still the other months' payments past due",
      a["filed"] and a["past_due"] == 0 and a["past_due_other"] == 2 and a["past_due_other_month"] == PREV, a)
con.close()

# ---- the route: counts only ----
r = j("get", f"/api/overview/attention?month={M}&entity_id={KHB}")
flat = json.dumps(r)
check("the route gives the new counter", all("past_due_other" in x and "past_due_other_month" in x for x in r["companies"]), r)
check("no amount is in Needs attention", not any(s in flat for s in ("77.77", "64.64", "90.09", "45.45")), flat)

# ---- the page ----
root = Path(__file__).resolve().parents[1]
js = (root / "static/js/pages/overview.js").read_text(encoding="utf-8")
nx = (root / "static/js/core/next.js").read_text(encoding="utf-8")
check("the page has the Past due in other months counter, opening the oldest month",
      '["past_due_other", "Past due in other months"' in js and "c.past_due_other_month" in js)
check("the register's mark takes a payment past its due date, whatever its word", "p.due_date < dayKey()" in nx)

readme = (root / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "attention_past_due_test" in readme)
check("the README says so", "Past due in other" in readme and "whatever its word" in readme)
print(f"\n{len(passed)} passed, {len(failures)} failed")
if failures:
    raise SystemExit(1)
