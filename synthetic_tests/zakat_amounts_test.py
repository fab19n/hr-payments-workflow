"""No zakat amount on the Overview or in Next up (owner, 4 December 2026), on made-up records only. Zakat is about 2.5% of
pay, so one payer's amount would tell their pay: like pay, a zakat payment keeps its name but never shows its amount, and
is left out of every total, so no figure shown, or the difference of two, is a zakat amount.

One made-up company with real unpaid payments through the real Next up (nextup.items) and the Overview's cards:
  - a statutory-type payment named Zakat, past due (rule 4) and another due soon (rule 5): named, no amount;
  - a bill-type payment named Zakat due soon (rule 5): a row of its own, named, no amount, and not in the bills' row;
  - a payment whose payee is a zakat board, its description naming no kind, past due and not on the statement imported
    (rule 3), grouped with a bill: named, and the group has no total;
  - a zakat payment paid in part (rule 8): named, no amount;
  - the Still to pay, excluding pay card leaves zakat out (bills_to_pay is the bills alone), and Due and overdue counts
    zakat apart (zakat_n) with none of it in its amounts.
Then every figure shown, and every sum or difference of two, is checked against each zakat amount and what is left of it.
EPF keeps its amount here, as the company has two people on its payroll (two salaried recurring payments); a company
with one person, or none known, shows no EPF, SOCSO or PCB amount either (owner, 18 December: one_person_statutory_test).

Run: .venv\\Scripts\\python -m synthetic_tests.zakat_amounts_test
"""
import itertools
import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-zakat-amounts-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import budget, config, db, nextup, overview as ov  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QZA", "name": "Quillmoor Zinnia Sdn Bhd", "accounts": [{"label": "Zinnia main", "bank": "Sample Bank", "number": "000-901"}]},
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


def write(why, *statements):
    con = db.connect()
    con.arm("user", "test: " + why)
    out = [con.execute(sql, args).lastrowid for sql, args in statements]
    con.commit()
    con.disarm()
    con.close()
    return out


meta = j("get", "/api/meta")
QZA = meta["entities"][0]["id"]
ACCT = meta["entities"][0]["accounts"][0]["id"]
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"
TODAY = date.fromisoformat(day(16))
j("post", "/api/months/open", json={"entity_id": QZA, "month": M})


def pay(desc, cat, amount, due, paid=None):
    return j("post", "/api/payments", json={"entity_id": QZA, "month": M, "description": desc, "category": cat, "amount": amount,
                                            "account_id": ACCT, "due_date": day(due), "paid_date": day(paid) if paid else None})["id"]


# Made-up amounts: none is the sum or difference of others (checked below).
ZS_LATE, ZS_SOON, ZB_SOON, ZP_LATE, Z_PART, Z_PART_FOUND = 125.00, 131.31, 142.42, 153.53, 164.64, 60.00
BILL_SOON, BILL_LATE, EPF = 47.47, 58.58, 271.17

z_late = pay("Zakat for April - sample", "statutory", ZS_LATE, 15)
z_soon = pay("Zakat for May - sample", "statutory", ZS_SOON, 18)
zb_soon = pay("Zakat board - sample", "utility", ZB_SOON, 18)
b_soon = pay("Stationery - sample", "utility", BILL_SOON, 18)
epf = pay("EPF for April - sample", "statutory", EPF, 15)
# a payment to a zakat board whose own words name no kind: known by its payee's name
board = j("post", "/api/payees", json={"entity_id": QZA, "name": "Lembaga Zakat - sample", "desc_template": "Monthly contribution - sample",
                                       "category": "utility", "amount": ZP_LATE, "due_day": 5, "month_offset": 0, "account_id": ACCT})["id"]
made = [r[0] for r in db.connect().execute("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (board, M))]
zp_late = made[0] if made else pay("Monthly contribution - sample", "utility", ZP_LATE, 5)
write("the payment is the board's", ("UPDATE payments SET payee_id = ?, description = 'Monthly contribution - sample', amount = ?, "
                                     "due_date = ? WHERE id = ?", (board, ZP_LATE, day(5), zp_late)))
b_late = pay("Courier - sample", "utility", BILL_LATE, 5)
z_part = pay("Zakat for March - sample", "utility", Z_PART, 3, paid=3)

# The month's statement, imported: a line paying part of the March zakat; the payments due on the 5th aren't on it.
sid = write("a statement", ("INSERT INTO statements (account_id, month, statement_date, opening, closing, imported_at, check_ok) "
                            "VALUES (?, ?, ?, 20000.5, 19940.5, ?, 1)", (ACCT, M, day(14), db.now())))[0]
write("its line", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status) "
                   "VALUES (?, 1, ?, 'TRANSFER TEST', ?, 19940.5, ?, 'matched')", (sid, day(3), -Z_PART_FOUND, z_part)))

# two people on the payroll (the staff records: two salaried recurring payments), so EPF is not one person's deductions
write("two salaried people", *[("INSERT INTO payees (entity_id, name, category, desc_template, active) VALUES (?, ?, 'salary', 'Salary', 1)",
                                (QZA, n)) for n in ("Sample staff one", "Sample staff two")])

con = db.connect()
check("each payment named Zakat, or paid to a zakat board, is zakat; the bills and EPF aren't",
      [budget.is_zakat_payment(con, con.execute("SELECT * FROM payments WHERE id = ?", (i,)).fetchone())
       for i in (z_late, z_soon, zb_soon, zp_late, z_part, b_soon, b_late, epf)] == [True] * 5 + [False] * 3)

rows = nextup.items(con, TODAY, QZA)
by = lambda pid: [r for r in rows if pid in (r["go"].get("payment_ids") or [r["go"].get("payment_id")])]
ZAKAT = [ZS_LATE, ZS_SOON, ZB_SOON, ZP_LATE, Z_PART, round(Z_PART - Z_PART_FOUND, 2)]
said = lambda r: any(f"{a:,.2f}" in r["text"] or f"{a:.2f}" in r["text"] for a in ZAKAT)

r = by(z_late)
check("rule 4: the late statutory zakat payment is named, with no amount or currency",
      len(r) == 1 and r[0]["rule"] == 4 and "Zakat for April - sample" in r[0]["text"] and r[0]["amount"] is None
      and r[0]["currency"] is None and not said(r[0]), r)
r = by(z_soon)
check("rule 5: the statutory zakat payment due soon is named, with no amount", len(r) == 1 and r[0]["rule"] == 5
      and "Zakat for May - sample" in r[0]["text"] and r[0]["amount"] is None and not said(r[0]), r)
r = by(zb_soon)
check("rule 5: a bill named zakat due soon is a row of its own, named, with no amount",
      len(r) == 1 and r[0]["rule"] == 5 and "Zakat board - sample" in r[0]["text"] and r[0]["amount"] is None and not said(r[0]), r)
bills = [x for x in rows if x["rule"] == 5 and x["due"] == day(18) and x["amount"] is not None]
check("...the bill due the same day keeps its amount, the zakat not in it", [x["amount"] for x in bills] == [BILL_SOON], bills)
r = by(zp_late)
check("rule 3: the payment to the zakat board, not on the statement, is named, and its group with a bill has no total",
      len(r) == 1 and r[0]["rule"] == 3 and "Monthly contribution - sample" in r[0]["text"] and "Courier - sample" in r[0]["text"]
      and r[0]["amount"] is None and not said(r[0]), r)
r = by(z_part)
check("rule 8: the zakat paid in part is named, with neither what was found nor what is left",
      len(r) == 1 and r[0]["rule"] == 8 and "Zakat for March - sample" in r[0]["text"] and r[0]["amount"] is None
      and "60.00" not in r[0]["text"] and not said(r[0]), r)
r = by(epf)
check("EPF of a company with two people on its payroll keeps its amount", len(r) == 1 and r[0]["amount"] == EPF, r)

due = ov.card(con, "due", M, QZA, TODAY)["companies"][0]
funds = ov.card(con, "funds", M, QZA, TODAY)["companies"][0]
check("Due and overdue counts zakat apart, with none of it in its amounts",
      due["overdue"]["zakat_n"] == 2 and due["soon"]["zakat_n"] == 2
      and due["overdue"]["sums"] == {"MYR": round(BILL_LATE + EPF, 2)} and due["soon"]["sums"] == {"MYR": BILL_SOON}, due)
check("Still to pay, excluding pay, leaves zakat out: the bills and EPF alone",
      funds["bills_to_pay"] == round(BILL_SOON + BILL_LATE + EPF, 2), funds)

# Every figure shown, and every sum or difference of two, against each zakat amount and what is left of it.
shown = [x["amount"] for x in rows if x["amount"] is not None]
shown += [float(m.replace(",", "")) for x in rows for m in re.findall(r"\d[\d,]*\.\d\d", x["text"])]
shown += [v for b in (due["overdue"], due["soon"]) for v in b["sums"].values()] + [funds["bills_to_pay"]]
figs = set(round(v, 2) for v in shown)
pairs = figs | {round(abs(a - b), 2) for a, b in itertools.combinations(figs, 2)} | {round(a + b, 2) for a, b in itertools.combinations(figs, 2)}
check("no figure shown, nor the sum or difference of two, is a zakat amount or what is left of one",
      not (pairs & set(ZAKAT)), sorted(pairs & set(ZAKAT)))

readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "zakat_amounts_test" in readme)
print(f"\n{len(passed)} passed, {len(failures)} failed")
if failures:
    raise SystemExit(1)
