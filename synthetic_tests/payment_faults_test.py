"""Three faults on payments of a company Kept in SQL Account, on made-up records only.

A month marked as filed: a person can't change or remove its payments, by any route (Save details and the bulk bar's paid date,
Remove this payment, Undo, linking, unlinking and moving an SQL voucher, explaining and undoing a bank line, the review screen).
Documents still attach, and a link that leaves the payment as it was still goes through. The matching the app does by itself
leaves a filed month alone (batch 7 A3: Create payments skips a voucher whose number is typed on a filed month's payment, and
names the month), and a company Kept here is as before but for Remove this payment, refused in a filed month for every
company (batch 7 A6).

A figure a person typed, or one planned as fixed, is never replaced by SQL's. A blank or estimated amount is still filled, an
amount SQL put there still follows the vouchers' total, and unlinking puts back what was there.

Linked SQL vouchers that don't add up to the payment are said on the payment and marked on its row, and nowhere that hides a
person's pay.

Run: .venv\\Scripts\\python -m synthetic_tests.payment_faults_test
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-payment-faults-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402
from synthetic_tests.flags import KEEP_GOING  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXS", "name": "Example Sql Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-301"}]},
    {"code": "EXK", "name": "Example Kept Trading", "uses_sql": False, "accounts": [{"label": "Current", "bank": "Example Bank", "number": "000-302"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900].encode("ascii", "backslashreplace").decode())
        if not KEEP_GOING:
            sys.exit(1)


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(method, path, **kw):
    return getattr(c, method)(BASE + path, headers=H, **kw)


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:500])
    return r.get_json()


def run(sql, args=()):
    con = db.connect()
    con.arm("user", "test: made-up records")
    out = con.execute(sql, args)
    last = out.lastrowid
    con.commit()
    con.close()
    return last


def q(sql, args=()):
    con = db.connect()
    got = [dict(r) for r in con.execute(sql, args)]
    con.close()
    return got


meta = j("get", "/api/meta")
ids = {e["code"]: e["id"] for e in meta["entities"]}
acct = {e["code"]: e["accounts"][0]["id"] for e in meta["entities"]}
EXS, EXK = ids["EXS"], ids["EXK"]
FILED, OPEN = "2026-09", "2026-10"
for eid in (EXS, EXK):
    for m in (FILED, OPEN):
        j("post", "/api/months/open", json={"entity_id": eid, "month": m})
BANK_GL, BANK_NAME = "310-1000", "BANK-EXAMPLE 0001"
run("INSERT INTO gl_accounts (entity_id, code, name) VALUES (?, ?, ?)", (EXS, BANK_GL, BANK_NAME))
run("UPDATE accounts SET gl_code = ? WHERE id = ?", (BANK_GL, acct["EXS"]))


# ---------- SQL vouchers, as SQL Account copies them ----------
def packet(rows):
    def attrs(r):
        return " ".join('%s="%s"' % (k, v) for k, v in r.items())
    return ('<?xml version="1.0" standalone="yes"?><DATAPACKET Version="2.0"><METADATA><FIELDS/><PARAMS/></METADATA><ROWDATA>'
            + "".join("<ROW %s/>" % attrs(r) for r in rows) + "</ROWDATA></DATAPACKET>")


_key = [100]


def voucher(no, amount, kind="PV", desc=None, day="2026-10-06"):
    _key[0] += 1
    money_in = kind == "OR"
    return {"DOCKEY": str(_key[0]), "DOCNO": no, "DOCTYPE": kind, "DOCDATE": day.replace("-", ""), "DESCRIPTION": desc or f"VOUCHER {no}",
            "DOCAMT": f"{amount:.2f}", "CANCELLED": "FALSE", "PAYMENTMETHODDESC": BANK_NAME,
            "DR": f"{amount if money_in else 0:.2f}", "CR": f"{0 if money_in else amount:.2f}"}


def paste(rows):
    pre = j("post", "/api/sql/preview", json={"entity_id": EXS, "text": packet(rows)})
    if "journal_lines" in pre:
        return j("post", "/api/sql/apply", json={"token": pre["token"]})
    return j("post", "/api/sql/apply", json={"token": pre["token"], "header_row": pre["header_row"], "mapping": pre["mapping"], "links": {}})


def vouchers(*specs):
    paste([voucher(*s) if isinstance(s, tuple) else voucher(**s) for s in specs])


def entry(no, amount=None):
    rows = q("SELECT id, amount FROM sql_entries WHERE doc_no = ? ORDER BY id", (no,))
    return next(r["id"] for r in rows if amount is None or r["amount"] == amount)


def link(no, pid, expect=200):
    return j("post", f"/api/sql/entries/{entry(no)}", expect, json={"payment_id": pid})


def unlink(no, expect=200):
    return j("post", f"/api/sql/entries/{entry(no)}/unlink", expect, json={})


def add(desc, amount=None, eid=EXS, month=OPEN, **kw):
    return j("post", "/api/payments", json={"entity_id": eid, "month": month, "description": desc, "category": "other", "amount": amount,
                                            "account_id": acct["EXS" if eid == EXS else "EXK"], "due_date": f"{month}-20", **kw})["id"]


def pay(pid):
    got = q("SELECT * FROM payments WHERE id = ?", (pid,))
    return got[0] if got else None


def amount(pid):
    return pay(pid)["amount"]


def made(no):
    j("post", f"/api/sql/entries/{entry(no)}", json={"create_payment": {}})
    return q("SELECT payment_id FROM sql_entries WHERE id = ?", (entry(no),))[0]["payment_id"]


def month_row(pid, eid=EXS, month=OPEN):
    return next(p for p in j("get", f"/api/month?entity={eid}&month={month}")["payments"] if p["id"] == pid)


# =============================== a typed or fixed figure is never replaced ===============================
vouchers(("PV-B1", 1000), ("PV-B2", 20))
typed = add("Typed figure", 1200)
link("PV-B1", typed)
check("a typed amount stays when one voucher is linked", amount(typed) == 1200, amount(typed))
link("PV-B2", typed)
check("...and stays when a second voucher is linked (it became their total, 1,020.00)", amount(typed) == 1200, amount(typed))
unlink("PV-B2")
check("...unlinking the second keeps it", amount(typed) == 1200, amount(typed))
link("PV-B2", typed)
unlink("PV-B1")
check("...unlinking the first, with the second still on it, keeps it", amount(typed) == 1200, amount(typed))
unlink("PV-B2")
check("...and so does unlinking the last", amount(typed) == 1200 and pay(typed)["amount_is_estimate"] == 0, pay(typed))

vouchers(("PV-G1", 1000), ("PV-G2", 20), ("PV-G3", 5))
same = add("Typed the same as the first voucher", 1000)
link("PV-G1", same)
link("PV-G2", same)
link("PV-G3", same)
check("a typed amount that is the first voucher's stays when more are linked", amount(same) == 1000, amount(same))
unlink("PV-G1")
unlink("PV-G2")
check("...and unlinking them leaves it", amount(same) == 1000, amount(same))

vouchers(("PV-F1", 1000), ("PV-F2", 200), ("PV-F3", 20))
covered = add("Typed, covered by two vouchers", 1200)
for no in ("PV-F1", "PV-F2", "PV-F3"):
    link(no, covered)
check("a typed amount two vouchers add up to is not changed by a third", amount(covered) == 1200, amount(covered))

j("post", "/api/payees", json={"entity_id": EXS, "name": "Fixed Retainer", "category": "other", "desc_template": "Fixed retainer {M}",
                               "amount": 750, "amount_varies": 0, "month_offset": 0, "due_day": 25, "account_id": acct["EXS"]})
payee = q("SELECT id FROM payees WHERE name = 'Fixed Retainer'")[0]["id"]
if not q("SELECT 1 FROM payments WHERE payee_id = ? AND month = ?", (payee, OPEN)):
    j("post", f"/api/payees/{payee}/add-to-month", json={"month": OPEN})
fixed = q("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (payee, OPEN))[0]["id"]
vouchers(("PV-R1", 700), ("PV-R2", 10))
link("PV-R1", fixed)
link("PV-R2", fixed)
check("a recurring payment's fixed amount is not replaced", amount(fixed) == 750, amount(fixed))

vouchers(("PV-C1", 400), ("PV-C2", 20))
blank = add("Blank until SQL says")
link("PV-C1", blank)
link("PV-C2", blank)
check("a blank amount is still filled, and two vouchers add up", amount(blank) == 420, amount(blank))
unlink("PV-C2")
check("...unlinking the second puts back the first's figure", amount(blank) == 400, amount(blank))
unlink("PV-C1")
check("...and unlinking the first blanks it again", amount(blank) is None, pay(blank))

vouchers(("PV-D1", 400), ("PV-D2", 20))
est = add("Estimated bill", 500)
run("UPDATE payments SET amount_is_estimate = 1 WHERE id = ?", (est,))
link("PV-D1", est)
link("PV-D2", est)
check("an estimate is still filled, and two vouchers add up", amount(est) == 420 and not pay(est)["amount_is_estimate"], pay(est))
unlink("PV-D1")
check("...with the first unlinked it follows what is left", amount(est) == 20, amount(est))
unlink("PV-D2")
check("...and with both unlinked the estimate is back", amount(est) == 500 and pay(est)["amount_is_estimate"] == 1, pay(est))

vouchers(("PV-E1", 300), ("PV-E2", 15))
from_sql = made("PV-E1")
link("PV-E2", from_sql)
check("a payment made from a voucher follows the total when a second is linked", amount(from_sql) == 315, amount(from_sql))
unlink("PV-E2")
check("...unlinking the second puts back exactly what was there", amount(from_sql) == 300, amount(from_sql))
link("PV-E2", from_sql)
unlink("PV-E1")
check("...and with the first unlinked it follows the one left", amount(from_sql) == 15, amount(from_sql))

vouchers(("PV-H1", 300), ("PV-H2", 15))
retyped = made("PV-H1")
j("patch", f"/api/payments/{retyped}", json={"amount": 333})
link("PV-H2", retyped)
check("a figure typed over SQL's is a person's from then on", amount(retyped) == 333, amount(retyped))

vouchers(("PV-I1", 300), ("PV-I2", 15))
old = made("PV-I1")
run("UPDATE payments SET amount_from_sql = NULL WHERE id = ?", (old,))  # as a payment made before update 49 is
link("PV-I2", old)
check("a payment made from a voucher before update 49 still follows the total", amount(old) == 315, amount(old))

vouchers(("PV-J1", 300), ("PV-J2", 15), ("PV-J3", 5))
old2 = made("PV-J1")
link("PV-J2", old2)
run("UPDATE payments SET amount_from_sql = NULL WHERE id = ?", (old2,))
unlink("PV-J1")
check("...and follows it when the voucher it was made from is unlinked", amount(old2) == 15, amount(old2))

vouchers(("PV-K1", 100), ("PV-K2", 15))
old_typed = add("Typed before update 49", 900)
run("UPDATE payments SET amount_from_sql = NULL WHERE id = ?", (old_typed,))
link("PV-K1", old_typed)
link("PV-K2", old_typed)
check("a typed amount from before update 49 is not replaced either", amount(old_typed) == 900, amount(old_typed))

vouchers(("PV-L1", 400), ("PV-L2", 20))
ticked = add("Estimate confirmed by hand", 410)
run("UPDATE payments SET amount_is_estimate = 1 WHERE id = ?", (ticked,))
j("patch", f"/api/payments/{ticked}", json={"amount_confirmed": True})
link("PV-L1", ticked)
link("PV-L2", ticked)
check("an amount ticked as the real figure is not replaced", amount(ticked) == 410, amount(ticked))


def before_update_49(pid, amount_):
    """The payment's row as update 49 found it: amount_from_sql and what a link replaced not kept yet."""
    run("""UPDATE payments SET amount = ?, amount_is_estimate = 0, planned_amount = NULL, planned_is_estimate = NULL,
           undo_link = NULL, amount_from_sql = NULL WHERE id = ?""", (amount_, pid))


def recurring(name, fixed_amount):
    j("post", "/api/payees", json={"entity_id": EXS, "name": name, "category": "other", "desc_template": name + " {M}",
                                   "amount": fixed_amount, "amount_varies": 0, "month_offset": 0, "due_day": 25, "account_id": acct["EXS"]})
    pid = q("SELECT id FROM payees WHERE name = ?", (name,))[0]["id"]
    if not q("SELECT 1 FROM payments WHERE payee_id = ? AND month = ?", (pid, OPEN)):
        j("post", f"/api/payees/{pid}/add-to-month", json={"month": OPEN})
    return q("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (pid, OPEN))[0]["id"]


# Until update 49 a second voucher always replaced the amount with the vouchers' total, recurring or not (SOCSO and EIS
# paid on two vouchers): such an amount is SQL's, so it still follows the vouchers left.
two_part = recurring("Example Levy Contributions", 900)
vouchers(("PV-P1", 853.65), ("PV-P2", 115.15))
link("PV-P1", two_part)
link("PV-P2", two_part)
before_update_49(two_part, 968.80)
unlink("PV-P2")
check("a recurring payment from before update 49 that is two vouchers' total follows the one left when the other is unlinked",
      amount(two_part) == 853.65, pay(two_part))
link("PV-P2", two_part)
check("...and is their total again when it is linked back", amount(two_part) == 968.80, pay(two_part))

vouchers(("PV-Q1", 600), ("PV-Q2", 300))
typed_two = add("Typed, two vouchers that don't add up to it", 1000)
link("PV-Q1", typed_two)
link("PV-Q2", typed_two)
run("UPDATE payments SET amount_from_sql = 0 WHERE id = ?", (typed_two,))
unlink("PV-Q2")
check("a typed amount (not SQL's) is not replaced when one of two vouchers that don't add up to it is unlinked",
      amount(typed_two) == 1000, pay(typed_two))
link("PV-Q2", typed_two)
check("...nor when it is linked back", amount(typed_two) == 1000, pay(typed_two))

one_part = recurring("Example Pest Control", 250)
p1 = pay(one_part)
vouchers({"no": "PV-T1", "amount": 250, "desc": p1["description"], "day": p1["due_date"]}, ("PV-T2", 20))
link("PV-T1", one_part)
before_update_49(one_part, 250)
link("PV-T2", one_part)
check("a recurring payment from before update 49 equal to its ONE voucher (same description and date) is not SQL's",
      amount(one_part) == 250, pay(one_part))

# =============================== the vouchers that don't add up ===============================
vouchers(("PV2612-014", 1000), ("PV2612-015", 20), ("PV2612-016", 180), ("OR-M1", 50, "OR"), ("OR-M2", 700, "OR"), ("PV-M3", 1300))
short = add("Equipment", 1200)
check("no vouchers, nothing said", month_row(short)["sql_difference"] is None)
link("PV2612-014", short)
check("one voucher short is said, with the reason", month_row(short)["sql_difference"]
      == "Entered here RM 1,200.00, but SQL PV2612-014 pays RM 1,000.00: RM 200.00 less in SQL.", month_row(short)["sql_difference"])
link("PV2612-015", short)
check("several are named with their total", month_row(short)["sql_difference"]
      == "Entered here RM 1,200.00, but SQL PV2612-014 and PV2612-015 pay RM 1,020.00 together: RM 180.00 less in SQL.",
      month_row(short)["sql_difference"])
link("PV2612-016", short)
check("once they add up nothing is said", month_row(short)["sql_difference"] is None, month_row(short)["sql_difference"])
link("OR-M1", short)
check("money coming back is taken off", month_row(short)["sql_difference"]
      == "Entered here RM 1,200.00, but SQL PV2612-014, PV2612-015, PV2612-016 and OR-M1 pay RM 1,150.00 together: RM 50.00 less in SQL.",
      month_row(short)["sql_difference"])
more = add("Furniture", 1250)
link("PV-M3", more)
check("more in SQL is said so", (month_row(more)["sql_difference"] or "").endswith("pays RM 1,300.00: RM 50.00 more in SQL."), month_row(more)["sql_difference"])
money_in = add("Rent received", 750, direction="in")
link("OR-M2", money_in)
check("money in is received, not paid", month_row(money_in)["sql_difference"]
      == "Entered here RM 750.00, but SQL OR-M2 receives RM 700.00: RM 50.00 less in SQL.", month_row(money_in)["sql_difference"])
vouchers(("PV-N1", 600, "PV", "SPLIT VOUCHER"), ("PV-N1", 400, "PV", "SPLIT VOUCHER"))
split = add("One voucher on two rows", 1000)
for sid in [r["id"] for r in q("SELECT id FROM sql_entries WHERE doc_no = 'PV-N1' ORDER BY id")]:
    j("post", f"/api/sql/entries/{sid}", json={"payment_id": split})
check("a voucher on several rows counts them all", month_row(split)["sql_difference"] is None, month_row(split)["sql_difference"])
vouchers(("PV-O1", 80))
dollars = add("Paid in another currency", 25)
link("PV-O1", dollars)
run("UPDATE payments SET currency = 'USD' WHERE id = ?", (dollars,))
check("another currency can't be compared with SQL's ringgit, so nothing is said", month_row(dollars)["sql_difference"] is None)
kept = add("Kept here bill", 90, eid=EXK)
run("UPDATE payments SET sql_ref = 'PV-X' WHERE id = ?", (kept,))
check("a company kept here is told nothing", month_row(kept, EXK)["sql_difference"] is None)
check("it blocks nothing: the payment is still changed", j("patch", f"/api/payments/{more}", json={"notes": "checked"})["ok"])

# a person's pay: said in the month's reply only, never where its amount is hidden
vouchers(("PV-S1", 8765.43))
salary = j("post", "/api/payments", json={"entity_id": EXS, "month": OPEN, "description": "Salary Example Person", "category": "salary",
                                          "amount": 9876.54, "due_date": f"{OPEN}-25", "account_id": acct["EXS"]})["id"]
link("PV-S1", salary)
check("a salary's difference is on the payment", "9,876.54" in (month_row(salary)["sql_difference"] or ""))
hidden = ["/api/next", f"/api/next?entity_id={EXS}", "/api/events", f"/api/overview?month={OPEN}"] + [
    f"/api/overview/{k}?month={OPEN}&entity_id={EXS}" for k in ("attention", "checklist", "due", "funds", "bank")]
leaks = [path for path in hidden if any(x in call("get", path).get_data(as_text=True)
                                        for x in ("9876.5", "9,876.5", "8765.4", "8,765.4", "1111.11", "1,111.11", "Entered here"))]
check("...and its amounts are nowhere on the Overview, Next up or the bell", not leaks, leaks)

# =============================== a filed month is read only ===============================
vouchers({"no": "PV-F10", "amount": 500, "day": "2026-09-08"}, {"no": "PV-F11", "amount": 60, "day": "2026-09-08"},
         {"no": "PV-F12", "amount": 77, "day": "2026-09-09"}, {"no": "PV-F13", "amount": 220, "day": "2026-09-10"},
         {"no": "PV-F14", "amount": 330, "day": "2026-09-11"})
rent = add("Filed rent", 500, month=FILED)
link("PV-F10", rent)
other = add("Filed cleaning", 90, month=FILED)
from_voucher = made("PV-F12")
check("(the payment made from the voucher is in the month to be filed)", pay(from_voucher)["month"] == FILED, pay(from_voucher))
moved = add("Filed insurance", 220, month=FILED)
link("PV-F13", moved)
vouchers({"no": "PV-F13", "amount": 240, "day": "2026-09-10", "desc": "VOUCHER PV-F13"})  # changed in SQL since it was linked
by_hand = add("Filed and paid by hand", 45, month=FILED, paid_date="2026-09-15")
unpaid = add("Filed, not paid", 310, month=FILED)
receipt = add("Filed receipt", 120, month=FILED, direction="in", paid_date="2026-09-16")
imp = q("SELECT id FROM sql_imports ORDER BY id LIMIT 1")[0]["id"]
invoice = run("""INSERT INTO sql_entries (import_id, entity_id, doc_no, doc_date, amount, kind, status)
                 VALUES (?, ?, 'IV-1', '2026-09-16', 120, 'invoice', 'invoice')""", (imp, EXS))
typed_ref = add("Filed, number typed in", 330, month=FILED, paid_date="2026-09-11")
j("patch", f"/api/payments/{typed_ref}", json={"sql_ref": "PV-F14"})

sid = run("INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok) VALUES (?, ?, 10000, 9000, ?, 1)",
          (acct["EXS"], OPEN, db.now()))
_line = [0]


def bank_line(amount_, desc="EXAMPLE TRANSFER", day="2026-10-02"):
    _line[0] += 1
    return run("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance) VALUES (?, ?, ?, ?, ?, 0)",
               (sid, _line[0], day, desc, amount_))


made_line, free_line, shared_line, hand_line, review_line = (bank_line(-33), bank_line(-310), bank_line(-400), bank_line(-45), bank_line(-310))
j("post", f"/api/statement-lines/{made_line}", json={"create_payment": {"description": "Filed from the bank", "month": FILED}})
from_line = q("SELECT payment_id FROM statement_lines WHERE id = ?", (made_line,))[0]["payment_id"]

# an Undo offered before the month was filed
offer_pay = j("post", "/api/payments", json={"entity_id": EXS, "month": FILED, "description": "Filed, just added", "category": "other",
                                             "amount": 12, "due_date": "2026-09-20"})
offer_note = j("patch", f"/api/payments/{other}", json={"notes": "before filing"})
j("post", "/api/months/close", json={"entity_id": EXS, "month": FILED, "closed": True})


def records():
    return {t: q(f"SELECT * FROM {t} ORDER BY 1") for t in ("payments", "sql_entries", "statement_lines", "statement_line_payments", "activity")}


def refused(name, method, path, body, words="September 2026 is filed for EXS"):
    before = records()
    r = call(method, path, json=body)
    said = (r.get_json() or {}).get("error", "")
    after = records()
    check(f"filed: {name} is refused, and says why", r.status_code in (400, 409) and said.startswith(words)
          and "Reopen it on the Monthly checklist first." in said, (r.status_code, said or r.data[:300]))
    check(f"filed: {name} changes nothing", after == before, {t: [x for x in after[t] if x not in before[t]] for t in after if after[t] != before[t]})


refused("changing the amount", "patch", f"/api/payments/{rent}", {"amount": 501})
refused("changing the description", "patch", f"/api/payments/{rent}", {"description": "Renamed"})
refused("setting a paid date (the bulk bar's)", "patch", f"/api/payments/{unpaid}", {"paid_date": "2026-09-30"})
refused("ticking the amount as the real figure", "patch", f"/api/payments/{rent}", {"amount_confirmed": True})
refused("removing a payment", "delete", f"/api/payments/{unpaid}", {})
check("filed: the sentence names the payment and what can't be done",
      (call("delete", f"/api/payments/{unpaid}", json={}).get_json() or {}).get("error")
      == "September 2026 is filed for EXS, so Filed, not paid can't be removed. Reopen it on the Monthly checklist first.")
refused("Undo of a payment added before filing", "post", "/api/undo", {"offers": offer_pay["undo"]["offers"]})
refused("Undo of details saved before filing", "post", "/api/undo", {"offers": offer_note["undo"]["offers"]})
refused("linking an SQL voucher that changes the payment", "post", f"/api/sql/entries/{entry('PV-F11')}", {"payment_id": other})
refused("unlinking an SQL voucher", "post", f"/api/sql/entries/{entry('PV-F10')}/unlink", {})
refused("unlinking the voucher a payment was made from (which removes it)", "post", f"/api/sql/entries/{entry('PV-F12')}/unlink", {})
open_pay = add("Open month target", 500)
refused("moving a voucher from it to another payment", "post", f"/api/sql/entries/{entry('PV-F10')}", {"payment_id": open_pay})
newer = entry("PV-F13", 240)
refused("moving the link to the voucher SQL gives now", "post", f"/api/sql/entries/{entry('PV-F13', 220)}/move-link",
        {"to": newer, "update_amount": True})
refused("linking a bank line to a payment not paid", "post", f"/api/statement-lines/{free_line}", {"payment_id": unpaid})
refused("linking one bank line to two payments", "post", f"/api/statement-lines/{shared_line}", {"payment_ids": [unpaid, other]})
refused("undoing a bank line (which removes the payment made from it)", "post", f"/api/statement-lines/{made_line}", {"payment_id": None})
refused("the review screen's link", "post", "/api/recon/apply",
        {"entity_id": EXS, "statement_id": sid, "checked": True, "rows": [{"line_id": review_line, "payment_id": unpaid, "keep_date": True}]})

# what still goes through
PDF = b"%PDF-1.4\n% made-up test file\n"
r = call("post", "/api/upload", data={"file": (io.BytesIO(PDF), "slip.pdf"), "payment_id": str(unpaid), "doc_type": "bank"},
         content_type="multipart/form-data")
check("filed: a document still attaches", r.status_code == 200, r.data[:300])
was = pay(receipt)
j("post", f"/api/sql/entries/{invoice}", json={"payment_id": receipt})
check("filed: a customer invoice still links to its receipt, which stays as it was", pay(receipt) == was)
was = pay(by_hand)
j("post", f"/api/statement-lines/{hand_line}", json={"payment_id": by_hand})
check("filed: a bank line that changes nothing in the payment (typed date and amount) still links", pay(by_hand) == was
      and q("SELECT payment_id FROM statement_lines WHERE id = ?", (hand_line,))[0]["payment_id"] == by_hand, pay(by_hand))
res = j("post", "/api/sql/entries/create-all", json={"entity_id": EXS})
check("filed: the matching the app does by itself skips the filed month (Create payments doesn't link a number typed in), "
      "and names it", q("SELECT payment_id FROM sql_entries WHERE id = ?", (entry("PV-F14"),))[0]["payment_id"] is None
      and any(x["month"] == FILED for x in res.get("filed", [])), res)

# a company kept here is as before
kept_filed = add("Kept here filed", 55, eid=EXK, month=FILED)
j("post", "/api/months/close", json={"entity_id": EXK, "month": FILED, "closed": True})
check("a company kept here is left as before: its filed month's payment can still be changed",
      call("patch", f"/api/payments/{kept_filed}", json={"amount": 56}).status_code == 200)
check("...but not removed, as for every company (batch 7 A6)", call("delete", f"/api/payments/{kept_filed}", json={}).status_code == 400
      and pay(kept_filed) is not None)

j("post", "/api/months/close", json={"entity_id": EXS, "month": FILED, "closed": False})
check("reopened: changed, unlinked and removed as usual", call("patch", f"/api/payments/{rent}", json={"amount": 501}).status_code == 200
      and call("post", f"/api/sql/entries/{entry('PV-F10')}/unlink", json={}).status_code == 200
      and call("post", f"/api/statement-lines/{made_line}", json={"payment_id": None}).status_code == 200
      and pay(from_line) is None and call("delete", f"/api/payments/{other}", json={}).status_code == 200)

# =============================== the register and the dialog ===============================
month = j("get", f"/api/month?entity={EXS}&month={OPEN}")
fx = tmp / "fixture.json"
fx.write_text(json.dumps({"exs": EXS, "month": OPEN, "short": more, "fine": split, "routes": {
    "/api/meta": j("get", "/api/meta"), f"/api/month?entity={EXS}&month={OPEN}": month,
    f"/api/next?entity_id={EXS}": j("get", f"/api/next?entity_id={EXS}")}}), encoding="utf-8")

PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {};
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, classList: { add() {}, remove() {} } };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, addEventListener() {} };
async function fetch(path) {
  const r = fx.routes[path] ?? (path.startsWith("/api/audit/status") ? { ok: true } : undefined);
  if (r === undefined) return { ok: false, status: 404, json: async () => ({ error: "not stubbed: " + path }) };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(r)) };
}
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams,
  localStorage: { getItem: () => null, setItem() {} }, window: {} });
const run = code => vm.runInContext(code, ctx);
const out = {};
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await new Promise(r => setTimeout(r, 30));
  run(`state.view = "entity"; state.entity = ${fx.exs}; state.month = "${fx.month}"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} }; state.reg = null; state.reg = null`);
  await run("render()");
  run("regState().shown = 500; regPaint()");
  out.reg = el("regPanel").innerHTML;
  run(`openPayment(${fx.short})`); out.short = el("drawer").innerHTML;
  run("closeDrawer(true)");
  run(`openPayment(${fx.fine})`); out.fine = el("drawer").innerHTML;
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
res = subprocess.run([shutil.which("node"), str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True,
                     encoding="utf-8", timeout=120)
o = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
check("the page script ran", o is not None, res.stderr[-800:])
if o:
    row_of = lambda pid: o["reg"].split(f'id="pay-{pid}"')[1].split("</tr>")[0]
    said = "Entered here RM 1,250.00, but SQL PV-M3 pays RM 1,300.00: RM 50.00 more in SQL."
    check("the register marks the row, with the reason to hover over or hear",
          "SQL differs" in row_of(more) and f'title="{said}"' in row_of(more) and f'<span class="sr-only">: {said}</span>' in row_of(more), row_of(more))
    check("...and no other row of a payment whose vouchers add up", "SQL differs" not in row_of(split), row_of(split))
    check("the payment dialog says why (its voucher nos. kept whole, never broken at the hyphen)", "pd-sqldiff" in o["short"]
          and said in re.sub(r'</?span[^>]*>', "", o["short"]) and '<span class="nb">' in o["short"].split("pd-sqldiff")[1], o["short"][:300])
    check("...and nothing when they add up", "pd-sqldiff" not in o["fine"])

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "payment_faults_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
