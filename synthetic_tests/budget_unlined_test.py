"""Payments with no budget line are shown and counted (approved 1 December 2026), on made-up records only. Three made-up
companies, each with a stored budget whose lines cover only some of the month's payments, and one month with no stored
budget. It checks:
  - the stored budget counts the month's payments with no line, paid and unpaid, as rows of their own (money received
    left out; a payment on a line counted once, through the line, also a line of another month);
  - what is still to pay, the funds to request, already paid (the money actually paid by the balance date, never a
    budget amount; a payment paid with no amount recorded said, never made up) and the Excel agree;
  - each row's section (its payment type's, or the line's own), date, done and estimate marks, and the approval sheet's
    rows in its order (budget.sheet), whose sections add up to what is still to pay in ringgit;
  - a line and a payment with no line that look like the same thing are warned of, nothing is linked by itself, Link to
    line counts them once, and Add to budget still works;
  - the Overview and Next up agree with the Budget, and the Overview never gives a figure that is one person's pay,
    not even less the other bills it shows: the funds card gives only what is still to pay except pay
    (bills, statutory payments, claims and the like), always, whatever pay is still to pay (a payment with no line, a line with or without its payment, a
    salary part paid, a month not set up), another currency's pay never being in it;
  - the page (its script run in Node): the rows marked in the tables, the figures, Already paid, the warnings, Link to
    line, and both print views.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_unlined_test
"""
import calendar
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-unlined-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from openpyxl import load_workbook  # noqa: E402

from hrp import budget, config, db, nextup, overview as ov  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402
from synthetic_tests.sheetcalc import Sheet  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "VWA", "name": "Varrowe Aster Sdn Bhd", "accounts": [
        {"label": "Everyday", "bank": "Sample Bank", "number": "000-701"},
        {"label": "Dollar pot", "bank": "Sample Bank", "number": "000-702", "currency": "USD"}]},
    {"code": "VWB", "name": "Varrowe Birch Sdn Bhd", "accounts": [
        {"label": "Main till", "bank": "Sample Bank", "number": "000-703"},
        {"label": "Dollar till", "bank": "Sample Bank", "number": "000-704", "currency": "USD"}]},
    {"code": "VWC", "name": "Varrowe Cedar Sdn Bhd", "accounts": [{"label": "Cedar account", "bank": "Sample Bank", "number": "000-705"}]},
    {"code": "VWD", "name": "Varrowe Damson Sdn Bhd", "accounts": [
        {"label": "Damson account", "bank": "Sample Bank", "number": "000-706"},
        {"label": "Damson dollars", "bank": "Sample Bank", "number": "000-707", "currency": "USD"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:700])


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(method, path, **kw):
    return getattr(c, method)(BASE + path, headers=H, **kw)


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:500])
    return r.get_json()


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


def write(why, *statements):
    con = db.connect()
    con.arm("user", "test: " + why)
    out = [con.execute(sql, args).lastrowid for sql, args in statements]
    con.commit()
    con.disarm()
    con.close()
    return out


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {(e["code"], a["currency"]): a["id"] for e in meta["entities"] for a in e["accounts"]}
CODE = {v: k for k, v in IDS.items()}
VWA, VWB, VWC, VWD = IDS["VWA"], IDS["VWB"], IDS["VWC"], IDS["VWD"]
M = db.current_cycle()
NEXT = db.shift_month(M, 1)
day = lambda d: f"{M}-{d:02d}"
AT = day(10)


def pay(eid, desc, cat, amount, due, paid=None, cur="MYR", month=None):
    return j("post", "/api/payments", json={"entity_id": eid, "month": month or M, "description": desc, "category": cat, "amount": amount,
                                            "account_id": ACCT[(CODE[eid], cur)], "due_date": day(due),
                                            "paid_date": day(paid) if paid else None})["id"]


def view(eid, as_at=AT, month=M):
    return j("get", f"/api/budget?entity={eid}&month={month}" + (f"&as_at={as_at}" if as_at else ""))


def by_desc(rows):
    return {r["description"]: r for r in rows}


def add_line(eid, desc=None, amount=None, currency="MYR", payment_id=None, month=None):
    body = {"entity_id": eid, "month": month or M, **({"payment_id": payment_id} if payment_id else
                                                      {"description": desc, "amount": amount, "currency": currency})}
    return j("post", "/api/budget/lines", json=body)["result"]


def patch(lid, expect=200, **fields):
    return j("patch", f"/api/budget/lines/{lid}", expect, json=fields)


def lines_of(eid, as_at=AT):
    return by_desc(view(eid, as_at)["lines"])


def cash(eid, month_, *lines_):
    """A made-up bank statement with these lines: (day, amount, payment id)."""
    sid = write("a statement", ("INSERT INTO statements (account_id, month, statement_date, imported_at, check_ok) VALUES (?, ?, ?, ?, 1)",
                                (ACCT[(CODE[eid], "MYR")], month_, f"{month_}-28", db.now())))[0]
    write("its lines", *[("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status) "
                          "VALUES (?, ?, ?, 'TRANSFER TEST', ?, 0, ?, 'matched')", (sid, n, f"{month_}-{d:02d}", amt, pid))
                         for n, (d, amt, pid) in enumerate(lines_, 1)])


# ---------- VWA: a budget with two lines, and payments that came after it was set up ----------
for e in (VWA, VWB, VWC, VWD):
    j("post", "/api/months/open", json={"entity_id": e, "month": M})
hall = pay(VWA, "Hall rent - test", "rental", 1500, 20, paid=6)
phone = pay(VWA, "Phone line - test", "utility", 90, 18)
j("post", "/api/budget/setup", json={"entity_id": VWA, "month": M})
hall_line = lines_of(VWA)["Hall rent - test"]["id"]
patch(hall_line, amount=1550)  # the line's budget differs from what was paid
water = pay(VWA, "Water supply - test", "utility", 200, 5, paid=4)
power = pay(VWA, "Power supply - test", "utility", 300, 22)
salary = pay(VWA, "Pay Ilse - test", "salary", 5000, 25)
claim = pay(VWA, "Claim form - test", "claim", None, 8, paid=7)
guess = pay(VWA, "Metered bill - test", "utility", 110, 12)
write("the metered bill's amount is an estimate", ("UPDATE payments SET amount_is_estimate = 1 WHERE id = ?", (guess,)))
part = pay(VWA, "Fitting works - test", "other", 1000, 9)
cash(VWA, M, (8, -400, part), (15, -600, part))
late = pay(VWA, "Paid later - test", "other", 75, 11, paid=14)
usd = pay(VWA, "Overseas tool - test", "other", 40, 21, cur="USD")
tenant = pay(VWA, "Tenant money - test", "receipt", 999, 5, paid=5)
moved = pay(VWA, "Moved bill - test", "other", 50, 15, month=NEXT)

v = view(VWA)
un = by_desc(v.get("unlined", []))
check("the stored budget counts the month's payments with no line, paid and unpaid, as rows of their own",
      set(un) == {"Water supply - test", "Power supply - test", "Pay Ilse - test", "Claim form - test", "Metered bill - test",
                  "Fitting works - test", "Paid later - test", "Overseas tool - test"}, sorted(un))
check("...money received is left out", "Tenant money - test" not in un and all(r["payment_id"] != tenant for r in v["lines"]))
check("...a payment on a line is counted through its line only", "Hall rent - test" not in un and "Phone line - test" not in un)
check("...each marked as a payment with no line", all(r["kind"] == "payment" and r["line_id"] is None for r in un.values())
      and all(r.get("kind") == "line" and r.get("line_id") == r["id"] for r in v["lines"]))
# still to pay as at the 10th: phone line 90; unlined power 300, salary 5000, estimate 110, fitting 1000 - 400, paid later 75
expect = round(90 + 300 + 5000 + 110 + 600 + 75, 2)
check("what is still to pay counts the lines and the payments with no line, each currency apart",
      v["totals"] == {"MYR": expect, "USD": 40}, v["totals"])
ap = v.get("already_paid", {}).get("MYR", {})
check("already paid is the money actually paid by the date, never a budget amount: 1,500 paid on the 1,550 line, the 200 water bill and "
      "the 400 part payment", ap.get("total") == 2100, ap)
check("...and a payment paid with no amount recorded is counted and said, not made up", (ap.get("count"), ap.get("unknown")) == (4, 1), ap)
check("...nothing paid after the date, and nothing for the foreign currency", "USD" not in v["already_paid"], v["already_paid"])
r10 = un.get("Fitting works - test", {})
check("a part paid payment with no line: what is left to pay, what was paid, its due date",
      (r10.get("net"), r10.get("paid_by"), r10.get("done"), r10.get("date")) == (600, 400, False, day(9)), r10)
cl = un.get("Claim form - test", {})
check("a done one with no amount: nothing left, paid with no amount recorded, dated the paid date",
      (cl.get("net"), cl.get("paid_by"), cl.get("done"), cl.get("date")) == (0, None, True, day(7)), cl)
pl = un.get("Paid later - test", {})
check("paid after the balance date: still to pay, not done, nothing paid yet, its due date",
      (pl.get("net"), pl.get("paid_by"), pl.get("done"), pl.get("date")) == (75, 0, False, day(11)), pl)
check("an unpaid estimate with no line is marked; a done or an exact one isn't",
      un.get("Metered bill - test", {}).get("unpaid_estimate") is True and not un.get("Power supply - test", {}).get("unpaid_estimate")
      and not cl.get("unpaid_estimate"))
hl = by_desc(v["lines"])["Hall rent - test"]
check("a done line: net 0, the money paid, dated the paid date", (hl.get("net"), hl.get("paid_by"), hl.get("done"), hl.get("date")) == (0, 1500, True, day(6)), hl)
check("...and as at a date before it was paid, not done and dated its due date",
      (lines_of(VWA, day(5))["Hall rent - test"].get("done"), lines_of(VWA, day(5))["Hall rent - test"].get("date")) == (False, day(20)))
check("each row sits in its payment type's part of the budget",
      un.get("Pay Ilse - test", {}).get("section") == "top" and un.get("Claim form - test", {}).get("section") == "top"
      and un.get("Power supply - test", {}).get("section") == "bottom" and hl.get("section") == "bottom"
      and un.get("Pay Ilse - test", {}).get("type_label") == "Salary", un.get("Pay Ilse - test"))

# a payment on a line of next month's budget, moved to this month: counted once, through that line
j("post", "/api/months/open", json={"entity_id": VWA, "month": NEXT})
j("post", "/api/budget/setup", json={"entity_id": VWA, "month": NEXT})
moved_to_line = add_line(VWA, payment_id=moved, month=NEXT)
write("the payment moved to this month, still on next month's line", ("UPDATE payments SET month = ? WHERE id = ?", (M, moved)))
held = view(VWA)
check("a payment on a line of another month's budget isn't counted again as one with no line",
      q("SELECT month FROM budget_lines WHERE payment_id = ?", (moved,)) == [{"month": NEXT}]
      and "Moved bill - test" not in by_desc(held["unlined"]) and held["totals"] == v["totals"], (sorted(by_desc(held["unlined"])), held["totals"]))
write("put back", ("UPDATE payments SET month = ? WHERE id = ?", (NEXT, moved)))
j("delete", f"/api/budget/lines/{moved_to_line}")

check("with no balance, the funds to request are not worked out", v["funds_to_request"] is None)
j("post", "/api/budget/header", json={"entity_id": VWA, "month": M, "balance": 1000, "as_at": AT})
v = view(VWA)
check("funds to request are what is still to pay, payments with no line counted, less the balance", v["funds_to_request"] == round(expect - 1000, 2), v["funds_to_request"])

# ---------- the Excel and the Overview agree ----------
r = call("get", f"/api/export/budget.xlsx?entity_id={VWA}&month={M}&as_at={AT}")
ws = load_workbook(io.BytesIO(r.data)).worksheets[0]
names = [str(ws[f"C{n}"].value) for n in range(14, ws.max_row + 1) if ws[f"C{n}"].value]
held = [x["description"] for x in v["lines"] + v["unlined"] if x in v["lines"] or not x["done"]]
gone = [x["description"] for x in v["unlined"] if x["done"]]
check("...and leaves out a payment with no line that is paid by the date",
      gone and not any(n == d or n.startswith((d + " - (Paid)", d + " (EST)")) for n in names for d in gone), (gone, names))
calc = Sheet(ws)  # the sheet's formulas worked out
check("the budget's Excel lists the payments with no line too, each row once, an estimate marked, and its total and funds to request agree",
      all(sum(n == d or n.startswith((d + " - (Paid)", d + " (EST)")) for n in names) == 1 for d in held)
      and "Pay Ilse - test" in names and "Metered bill - test (EST)" in names
      and calc.value("F8") == v["funds_to_request"] and round(calc.value("F6"), 2) == v["totals"]["MYR"], (names, calc.value("F8")))
TODAY = date.fromisoformat(AT)


def funds(eid, month=M):
    with db.connect() as con:
        return ov.card(con, "funds", month, eid, TODAY)["companies"][0]


f = funds(VWA)
check("the Overview's funds card gives its figure, excluding pay, while the salary is still to pay: the bills only, the salary in none of it",
      f.get("bills_to_pay") == round(expect - 5000, 2) and not {"pay_hidden", "funds", "still_to_pay", "balance", "bank"} & set(f) and "5000" not in json.dumps(f), f)
write("the salary paid before the balance date, to see the card does not change", ("UPDATE payments SET paid_date = ? WHERE id = ?", (day(9), salary)))
f2, without = funds(VWA), view(VWA)
write("the salary not paid, as before", ("UPDATE payments SET paid_date = NULL WHERE id = ?", (salary,)))
check("...and the same figure once the salary is paid by the date (paying pay changes nothing in it), the Budget's own total being the same then",
      f2 == f and without["totals"]["MYR"] == round(expect - 5000, 2) == f2["bills_to_pay"], (f, f2, without["totals"]))
only_here = add_line(VWA, "Only on the budget - test", 7)  # so the budget's totals differ from the payments' own
legacy = next(e for e in j("get", f"/api/overview?month={M}&as_at_{VWA}={AT}")["entities"] if e["entity"]["id"] == VWA)
check("...and so do the Overview's per-company totals, the stored budget's own line counted",
      legacy["budget"] == view(VWA)["totals"] == {"MYR": round(expect + 7, 2), "USD": 40}, legacy["budget"])
j("delete", f"/api/budget/lines/{only_here}")


def next_up(eid, on=AT):
    with db.connect() as con:
        return nextup.items(con, date.fromisoformat(on), eid)


rows_nu = next_up(VWA, day(11))
dated = {r["due"]: r for r in rows_nu if r["rule"] == 5 and r["month"] == M and r["amount"] is not None and r["currency"] == "MYR"}
mine = {d: round(sum(x["net"] or 0 for x in view(VWA, day(11))["lines"] + view(VWA, day(11))["unlined"]
                     if x["due_date"] == d and x["currency"] == "MYR"), 2) for d in dated}
check("Next up's amounts for a date are what the Budget has left on that date, payments with no line too",
      day(12) in dated and all(dated[d]["amount"] == mine[d] for d in dated), ({d: r["amount"] for d, r in dated.items()}, mine))
pay_day = next_up(VWA, day(20))  # the salary, due on the 25th, is in the list's window from here
check("...and none of its rows shows the salary or names its person, the salary being in the list",
      any("salar" in r["text"].lower() for r in pay_day)
      and not any(x in json.dumps(rows_nu + pay_day) for x in ("5,000", "5000", "Ilse")), [r["text"] for r in pay_day])

# ---------- the approval sheet's rows, in its order ----------
j("post", "/api/setup/payment_types", json={"fields": {"key": "zz_added", "label": "Added kind (test)", "direction": "out"}})
extra = {}
for desc, cat in (("Other pay - test", "other"), ("Rent two - test", "rental"), ("Statutory - test", "statutory"), ("Director - test", "director"),
                  ("Advice - test", "consultant"), ("Trip claim - test", "claim_overseas"), ("Transfer - test", "transfer"), ("Added - test", "zz_added")):
    extra[desc] = pay(VWA, desc, cat, 10, 26)
typed_one = add_line(VWA, "Typed without a type - test", 5)
typed_top = add_line(VWA, "Typed put at the top - test", 6)
patch(typed_top, section="top")
patch(hall_line, section="top")
moved_line = add_line(VWA, payment_id=extra["Rent two - test"])
usd_line = add_line(VWA, "Dollar typed - test", 3, currency="USD")


def sheet(eid, as_at=AT, month=M):
    with db.connect() as con:
        return budget.sheet(con, eid, month, as_at)


s = sheet(VWA)
top = [r["description"] for r in s["sections"]["top"]]
bottom = [r["description"] for r in s["sections"]["bottom"]]
unlisted = {r["description"] for r in view(VWA)["unlined"] if r["done"]}  # paid, with no line: not on the sheet
listed = lambda names: [n for n in names if n not in unlisted]
check("the sheet's top part: director, salary, consultant, staff claim, overseas claim, then the others in Setup's order, "
      "rows with no type last, and a line chosen for the top there",
      top == listed(["Director - test", "Pay Ilse - test", "Advice - test", "Claim form - test", "Trip claim - test", "Hall rent - test",
                     "Typed put at the top - test"]), top)
check("...the bottom part: statutory, utility, rental, transfer, other, added types, no type last; in each, the lines in the "
      "budget's order, then the payments with no line by due date",
      bottom == listed(["Statutory - test", "Phone line - test", "Water supply - test", "Metered bill - test", "Power supply - test",
                        "Rent two - test", "Transfer - test", "Fitting works - test", "Paid later - test", "Other pay - test",
                        "Added - test", "Typed without a type - test"]), bottom)
check("...other currencies apart, never in a ringgit part or figure",
      [r["description"] for r in s["other"]] == ["Overseas tool - test", "Dollar typed - test"]
      and all(r["currency"] == "MYR" for k in s["sections"] for r in s["sections"][k]), [r["description"] for r in s["other"]])
now = view(VWA)
check("...the parts add up to what is still to pay in ringgit on the Budget page, with the same figures",
      round(sum(s["section_totals"].values()), 2) == now["totals"]["MYR"] == s["totals"]["MYR"] and s["already_paid"] == now["already_paid"]
      and s["funds_to_request"] == now["funds_to_request"] and s["requisition"] == now["requisition"] and s["balance"] == 1000,
      (s["section_totals"], s["totals"], now["totals"]))
keys = ("description", "net", "paid_by", "done", "date", "currency", "section", "gross", "allowance", "unpaid_estimate")
check("...and every row is the Budget page's row",
      sorted(json.dumps([r.get(k) for k in keys]) for p in s["sections"].values() for r in p) ==
      sorted(json.dumps([r.get(k) for k in keys]) for r in now["lines"] + now["unlined"]
             if r["currency"] == "MYR" and not (r in now["unlined"] and r["done"])))
chosen = next(r for r in now["lines"] if r["id"] == typed_top)
check("a line gives its section, its own choice and what following its type would give",
      (chosen.get("section"), chosen.get("section_override"), chosen.get("type_section")) == ("top", "top", "bottom"), chosen)
patch(hall_line, section=None)
j("delete", f"/api/budget/lines/{typed_one}"), j("delete", f"/api/budget/lines/{typed_top}"), j("delete", f"/api/budget/lines/{moved_line}")
j("delete", f"/api/budget/lines/{usd_line}")
for pid in extra.values():
    j("delete", f"/api/payments/{pid}")

# ---------- likely counted twice ----------
v = view(VWA)
check("no typed line, no warning", v.get("double_counts") == [] and v.get("typed_and_unlined") is False, (v.get("double_counts"), v.get("typed_and_unlined")))
blank = add_line(VWA, "Something blank - test", None)
check("...a typed line with no amount covers nothing", view(VWA).get("typed_and_unlined") is False)
patch(blank, description="Power supply - test")
check("...and, counting nothing, is not paired with the payment of the same description: Link to line would take the "
      "payment's money out of what is still to pay", view(VWA).get("double_counts") == [], view(VWA).get("double_counts"))
patch(blank, amount=0)
check("...nor is a line of 0", view(VWA).get("double_counts") == [])
patch(blank, amount=12)
check("a typed line with an amount beside payments with no line: they are said to be counted", view(VWA).get("typed_and_unlined") is True)
j("delete", f"/api/budget/lines/{blank}")
same_words = add_line(VWA, "  POWER SUPPLY - Test ", 300)
usd_words = add_line(VWA, "Metered bill - test", 110, currency="USD")
phone_line = lines_of(VWA)["Phone line - test"]["id"]
patch(phone_line, payment_id=None)
write("the phone line's words changed, its recurring payment kept the same as the payment's",
      ("UPDATE budget_lines SET payee_id = 9001, description = 'Telephone - test' WHERE id = ?", (phone_line,)),
      ("INSERT INTO payees (id, entity_id, name, category, desc_template) VALUES (9001, ?, 'Phone test', 'utility', 'Phone test')", (VWA,)),
      ("UPDATE payments SET payee_id = 9001 WHERE id = ?", (phone,)))
v = view(VWA)
pairs = {(x["line_id"], x["payment_id"]): x for x in v.get("double_counts", [])}
check("a line with no payment and a payment with no line with the same description (capitals aside) are warned of",
      (same_words, power) in pairs and pairs[(same_words, power)]["why"] == "same description", v.get("double_counts"))
check("...and ones of the same recurring payment", (phone_line, phone) in pairs and pairs[(phone_line, phone)]["why"] == "same recurring payment",
      v.get("double_counts"))
check("...never across currencies", not any(x["line_id"] == usd_words for x in v.get("double_counts", [])) and len(pairs) == 2, v.get("double_counts"))
check("...and nothing is linked by itself: both stay as they are, and both are counted",
      q("SELECT payment_id FROM budget_lines WHERE id IN (?, ?)", (same_words, phone_line)) == [{"payment_id": None}] * 2
      and {"Power supply - test", "Phone line - test"} <= set(by_desc(v["unlined"])))
before = view(VWA)["totals"]["MYR"]
logs = lambda: q("SELECT COUNT(*) AS n FROM activity")[0]["n"]
patch(same_words, payment_id=power, if_unlinked=True)
after = view(VWA)
check("Link to line counts the pair once, through the line", after["totals"]["MYR"] == round(before - 300, 2)
      and "Power supply - test" not in by_desc(after["unlined"]) and not any(x["line_id"] == same_words for x in after["double_counts"]), (before, after["totals"]))
n = logs()
patch(same_words, payment_id=power, if_unlinked=True)
check("...pressed again it writes nothing", logs() == n)
r = call("patch", f"/api/budget/lines/{same_words}", json={"payment_id": guess, "if_unlinked": True})
e = (r.get_json(silent=True) or {}).get("error", "")
check("...and on a line linked meanwhile it is refused, the line left as it was",
      r.status_code == 400 and "another payment" in e
      and q("SELECT payment_id FROM budget_lines WHERE id = ?", (same_words,))[0]["payment_id"] == power, (r.status_code, e))
if r.status_code == 200:  # only without the guard: put back, so the checks after it still say something
    patch(same_words, payment_id=power)
t0 = view(VWA)["totals"]
add_line(VWA, payment_id=guess)
v = view(VWA)
check("Add to budget still works: the payment moves to a line of its own, the total unchanged",
      "Metered bill - test" in by_desc(v["lines"]) and "Metered bill - test" not in by_desc(v["unlined"]) and v["totals"] == t0, (t0, v["totals"]))

# a typed line with no payment and a line with a blank amount whose payment was paid
blank_paid = pay(VWA, "Blank paid - test", "other", 20, 3, paid=3)
blid = add_line(VWA, payment_id=blank_paid)
patch(blid, amount=None)
bp = next(r for r in view(VWA)["lines"] if r["id"] == blid)
check("a line with no amount whose payment is paid by the date is done: nothing left, the money paid",
      (bp.get("done"), bp.get("net"), bp.get("to_pay"), bp.get("paid_by")) == (True, 0, 0, 20), bp)

# ---------- the Overview's privacy rule: no figure that is one person's pay ----------
PAYS = ("5000", "5,000", "4321.09", "4,321.09")


def bills(f, want, *amounts):
    """True when the funds card gives the bills' figure (want) and nothing worked out with pay: no total, funds to request, shortfall or
    balance, no hiding, and none of the amounts anywhere in it."""
    text = json.dumps(f)
    return (f.get("bills_to_pay") == want and f.get("set_up") is True and not {"pay_hidden", "funds", "still_to_pay", "balance", "bank", "empty"} & set(f)
            and not any(str(a) in text for a in amounts))


# VWB: a budget set up before anything else, so every payment has no line
j("post", "/api/budget/setup", json={"entity_id": VWB, "month": M})
j("post", "/api/budget/header", json={"entity_id": VWB, "month": M, "balance": 100, "as_at": AT})
sal = pay(VWB, "Pay Omari - test", "salary", 4321.09, 25)
f = funds(VWB)
check("Overview: with only a salary with no line left to pay, the card gives the bills' figure (nothing), the salary nowhere in it", bills(f, 0, 4321.09, "4,321.09", 4221.09), f)
bill_usd = pay(VWB, "Dollar bill - test", "utility", 77, 21, cur="USD")
check("...another currency's bill is in no ringgit figure", bills(funds(VWB), 0, 4321.09), funds(VWB))
water_b = pay(VWB, "Water for B - test", "utility", 33, 22)
check("...a ringgit bill beside it: just that bill, so no figure less the bill Due and overdue shows is the salary",
      bills(funds(VWB), 33, 4321.09, 4354.09, 4254.09), funds(VWB))
j("delete", f"/api/payments/{water_b}")
lid = add_line(VWB, payment_id=sal)
check("...a salary on a line alone: not in the figure", bills(funds(VWB), 0, 4321.09), funds(VWB))
patch(lid, payment_id=None)
j("delete", f"/api/payments/{sal}")
check("...a salary line that lost its payment is still pay, not a hand-typed line", q("SELECT category, payment_id FROM budget_lines WHERE id = ?", (lid,))
      == [{"category": "salary", "payment_id": None}] and bills(funds(VWB), 0, 4321.09), funds(VWB))
typed = add_line(VWB, "Sundry - test", 15)
check("...a typed line beside it is the figure, with no type counted as other: the salary line is still left out",
      bills(funds(VWB), 15, 4321.09, 4336.09), funds(VWB))
j("delete", f"/api/budget/lines/{lid}")
f = funds(VWB)
check("...a typed line with no payment type counts as other, as before: alone, it is the figure",
      bills(f, 15), f)
j("delete", f"/api/budget/lines/{typed}")
part_sal = pay(VWB, "Pay Ruya - test", "salary", 5000, 12)
cash(VWB, M, (8, -1200, part_sal))
f = funds(VWB)
check("...a salary part paid, with no line: what is left of it is in no figure", bills(f, 0, 3800, "3,800", 5000, 1200), f)
lid = add_line(VWB, payment_id=part_sal)
check("...the same on a line", bills(funds(VWB), 0, 3800, 5000, 1200), funds(VWB))
write("the payment given another type since its line was made", ("UPDATE payments SET category = 'other' WHERE id = ?", (part_sal,)))
check("...a line made from a salary stays pay although its payment's type was changed since", bills(funds(VWB), 0, 3800), funds(VWB))
write("the type put back", ("UPDATE payments SET category = 'salary' WHERE id = ?", (part_sal,)))
paid_sal = pay(VWB, "Pay Gita - test", "salary", 700, 8, paid=8)
bill_b = pay(VWB, "Gas for B - test", "utility", 44, 27)
j("delete", f"/api/budget/lines/{lid}")
j("delete", f"/api/payments/{part_sal}")
f = funds(VWB)
check("...once no pay is left to pay (a salary already paid), the figure is the bills' all the same", bills(f, 44), f)
j("delete", f"/api/payments/{bill_b}"), j("delete", f"/api/payments/{paid_sal}")
part_sal = pay(VWB, "Pay Ruya - test", "salary", 5000, 12)
cash(VWB, M, (9, -1200, part_sal))
nu = next_up(VWB)
check("Next up counts the salary with no line, with no amount and no name of its person",
      any("salar" in r["text"].lower() for r in nu) and not any(x in json.dumps(nu) for x in ("3,800", "3800", "5,000", "5000", "Ruya")), [r["text"] for r in nu])
# VWC: no stored budget
pay(VWC, "Pay Tamsin - test", "director", 5000, 25)
check("a month not set up with pay alone left to pay: no bills, no pay", bills(funds(VWC), 0, 5000), funds(VWC))
pay(VWC, "Cedar bill - test", "utility", 10, 24)
check("...with a bill beside it, just the bill", bills(funds(VWC), 10, 5000, 5010), funds(VWC))
write("the director's pay paid before the date", ("UPDATE payments SET paid_date = ? WHERE entity_id = ? AND category = 'director'", (day(8), VWC)))
f = funds(VWC)
check("...and the same once the pay is paid", bills(f, 10), f)
write("not paid again", ("UPDATE payments SET paid_date = NULL WHERE entity_id = ? AND category = 'director'", (VWC,)))

# one person's pay beside a bill that Due and overdue shows, however the budget holds the two: the card gives no figure
SAL, BILL = 5123.45, 111.11


def beside_a_bill(setup, other=None):
    """VWD emptied, then a salary and a water bill due in 3 days, held one way, with a balance of 100 (a month not set
    up keeps none). Returns the funds card and what Due and overdue adds up for the days ahead."""
    write("VWD emptied", ("DELETE FROM budget_lines WHERE entity_id = ?", (VWD,)), ("DELETE FROM budgets WHERE entity_id = ?", (VWD,)),
          ("DELETE FROM payments WHERE entity_id = ?", (VWD,)))
    bill = lambda: pay(VWD, "Water for D - test", "utility", BILL, 13)
    salaried = lambda: pay(VWD, "Pay Oriane - test", "salary", SAL, 25)
    stored = lambda: j("post", "/api/budget/setup", json={"entity_id": VWD, "month": M})
    if setup == "the bill on a line, the salary with none":
        bill(), stored(), salaried()
    elif setup == "the salary on a line, the bill with none":
        salaried(), stored(), bill()
    elif setup == "both on lines":
        salaried(), bill(), stored()
    elif setup == "a salary line that lost its payment":
        sal = salaried()
        stored(), bill()
        patch(lines_of(VWD)["Pay Oriane - test"]["id"], payment_id=None)
        j("delete", f"/api/payments/{sal}")
    elif setup == "neither on a line":
        stored(), bill(), salaried()
    else:  # a month not set up
        salaried(), bill()
    if other:
        pay(VWD, *other)
    if setup != "a month not set up":
        j("post", "/api/budget/header", json={"entity_id": VWD, "month": M, "balance": 100, "as_at": AT})
    with db.connect() as con:
        due = ov.card(con, "due", M, VWD, TODAY)["companies"][0]
    return funds(VWD), due["soon"]["sums"]


for setup in ("the bill on a line, the salary with none", "the salary on a line, the bill with none", "both on lines",
              "a salary line that lost its payment", "neither on a line", "a month not set up"):
    f, shown = beside_a_bill(setup)
    check(f"one salary beside a bill Due and overdue shows ({setup}): the funds card gives that bill and no more, so no figure less it is the salary",
          shown == {"MYR": BILL} and bills(f, BILL, SAL, "5,123.45", 5234.56, 5134.56), (f, shown))
for what, row in (("two people's salaries", ("Pay Lucan - test", "salary", 700, 26)),
                  ("one person's salary and allowance, as two payments", ("Allowance Oriane - test", "director", 2000, 26))):
    f, _ = beside_a_bill("the bill on a line, the salary with none", row)
    check(f"{what} beside a bill: the bill only, the pay in no figure", bills(f, BILL, SAL, row[2]), f)
beside_a_bill("the salary on a line, the bill with none")
write("the salary paid before the balance date", ("UPDATE payments SET paid_date = ? WHERE entity_id = ? AND category = 'salary'", (day(9), VWD)))
f = funds(VWD)
check("...the salary paid by the balance date: the same figure", bills(f, BILL), f)
write("paid only after the balance date", ("UPDATE payments SET paid_date = ? WHERE entity_id = ? AND category = 'salary'", (day(11), VWD)))
check("...paid after it, it is still to pay from that balance: the same figure, not the pay", bills(funds(VWD), BILL, SAL), funds(VWD))
write("not a ringgit salary but a dollar one", ("UPDATE payments SET paid_date = NULL, currency = 'USD' WHERE entity_id = ? AND category = 'salary'", (VWD,)),
      ("UPDATE budget_lines SET currency = 'USD' WHERE entity_id = ? AND category = 'salary'", (VWD,)))
f = funds(VWD)
check("...pay in another currency is in no ringgit figure: the same figure", bills(f, BILL, SAL), f)

# a pay type given a legal deadline (Setup › Payment types takes one for any type): Next up still shows no pay
SALARY_TYPE = q("SELECT id FROM payment_types WHERE key = 'salary'")[0]["id"]
mon = lambda m: calendar.month_abbr[int(m[5:7])]


def deadline(offset, on):
    j("patch", f"/api/setup/payment_types/{SALARY_TYPE}", json={"fields": {"legal_due_offset": offset, "legal_due_day": on}})


def paying(on, due=13, second=False):
    """VWD emptied, then a salary (and with second, another person's) and a statutory payment due the same day. Returns
    Next up's rows on the day given: the ones about salaries, and all of them; with the salaries' ids."""
    write("VWD emptied", ("DELETE FROM budget_lines WHERE entity_id = ?", (VWD,)), ("DELETE FROM budgets WHERE entity_id = ?", (VWD,)),
          ("DELETE FROM payments WHERE entity_id = ?", (VWD,)))
    ids = [pay(VWD, "Pay Oriane - test", "salary", SAL, due)]
    if second:
        ids.append(pay(VWD, "Pay Lucan - test", "salary", 700, due))
    pay(VWD, "Levy for D - test", "statutory", BILL, due)
    found = next_up(VWD, on)
    return [r for r in found if r["rule"] in (3, 4, 5) and "salar" in r["text"].lower()], found, ids


def unnamed(mine, found):
    text = json.dumps(found)
    return bool(mine) and all(r["amount"] is None and r["currency"] is None for r in mine) \
        and not any(x in text for x in ("Oriane", "Lucan", "5,123.45", "5123.45", "5,823.45", "700.00"))


deadline("1", 7)
named = f"Pay salaries for {calendar.month_name[int(M[5:7])]}"
legal = f"7 {mon(NEXT)}"
mine, found, ids = paying(day(10))
check("Next up with a legal deadline on the salary type, before the salary is due: one row, counted, with no name or amount",
      unnamed(mine, found) and [(r["rule"], r["text"]) for r in mine] == [(5, f"{named} (1 payment; legal deadline {legal})")]
      and mine[0]["go"].get("payment_id") == ids[0], [(r["rule"], r["text"], r["amount"]) for r in mine])
check("...while a statutory payment due the same day keeps its name and what is left to pay",
      any(r["text"].startswith("Pay Levy for D - test for ") and r["amount"] == BILL for r in found), [r["text"] for r in found])
mine, found, ids = paying(day(16))
check("...past due, waiting for its statement, it is still listed, the same way",
      unnamed(mine, found) and [(r["rule"], r["state"], r["text"]) for r in mine]
      == [(4, "overdue", f"{named} (1 payment; legal deadline {legal})")], [(r["rule"], r["text"], r["amount"]) for r in mine])
mine, found, ids = paying(day(16), second=True)
check("...two salaries with one due date are one row, counted, opening both",
      unnamed(mine, found) and [r["text"] for r in mine] == [f"{named} (2 payments; legal deadline {legal})"]
      and sorted(mine[0]["go"].get("payment_ids", [])) == sorted(ids), [(r["text"], r["go"], r["amount"]) for r in mine])
mine, found, ids = paying(f"{NEXT}-10")
check("...past the legal deadline: the same, saying the penalty risk",
      unnamed(mine, found) and [r["text"] for r in mine] == [f"{named} (1 payment; past the legal deadline of {legal}: penalty risk)"],
      [(r["rule"], r["text"], r["amount"]) for r in mine])
cash(VWD, M, (20, -1, None))
for second, ask in ((False, "link its bank line or enter the paid date"), (True, "link their bank lines or enter the paid dates")):
    mine, found, ids = paying(day(16), second=second)
    check(f"...not on the statement imported: the same, asking to {ask}",
          unnamed(mine, found) and [r["text"] for r in mine]
          == [f"{named} ({1 + second} payment{'s' if second else ''}; not on the {mon(M)} statement: {ask})"],
          [(r["rule"], r["text"], r["amount"]) for r in mine])
write("VWD's statement taken out", ("DELETE FROM statement_lines WHERE statement_id IN (SELECT id FROM statements WHERE account_id = ?)",
                                    (ACCT[("VWD", "MYR")],)), ("DELETE FROM statements WHERE account_id = ?", (ACCT[("VWD", "MYR")],)))
deadline("0", 18)  # a deadline before the due date, itself near: rules 3 and 4's row, for a salary not yet in the one-row rule
mine, found, ids = paying(day(16), due=28)
check("...and rules 3 and 4's row for a deadline near, the salary not due for a while, names and totals nothing",
      unnamed(mine, found) and [r["rule"] for r in mine] == [4], [(r["rule"], r["text"], r["amount"]) for r in mine])
deadline(None, None)

# ---------- a month with no stored budget ----------
w = view(VWC, as_at=day(26))
check("a month with no stored budget: the same rows, split at the date, with what was actually paid",
      w["stored"] is False and all(r.get("kind") == "payment" for r in w["to_pay"] + w["paid"]) and w.get("already_paid") == {}
      and w.get("section_names") == {"top": "Salary and claim payments", "bottom": "Statutory and utility payments"}, w.get("already_paid"))
s = sheet(VWC)
check("...and its sheet from them", s["stored"] is False and [r["description"] for r in s["sections"]["top"]] == ["Pay Tamsin - test"]
      and [r["description"] for r in s["sections"]["bottom"]] == ["Cedar bill - test"] and s["balance"] is None
      and s["requisition"] == {"buffer_pct": None, "typed": None, "suggested": None, "used": None}, s["sections"])

# ---------- the page ----------
page_view = view(VWA)
clean_view = json.loads(json.dumps(page_view))
clean_view.update(unlined=[], double_counts=[], typed_and_unlined=False)
worked_view = view(VWC, as_at=day(26))
fixture = {"vwa": VWA, "vwc": VWC, "month": M, "routes": {"/api/meta": j("get", "/api/meta")},
           "budgets": {"mixed": page_view, "clean": clean_view, "worked": worked_view}}
fx = tmp / "fixture.json"
fx.write_text(json.dumps(fixture), encoding="utf-8")
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, posts = [], docListeners = {};
let budgetNow = null;
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, listeners: {},
  classList: { add() {}, remove() {}, contains() { return false; } }, addEventListener(t, f) { (this.listeners[t] ||= []).push(f); },
  querySelectorAll() { return []; }, querySelector() { return null; }, setAttribute() {}, removeAttribute() {}, focus() {}, remove() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], getElementById: () => null,
  addEventListener(t, f) { (docListeners[t] ||= []).push(f); } };
async function fetch(path, init = {}) {
  if (init.method && init.method !== "GET") {
    posts.push([init.method, path, init.body && typeof init.body === "string" ? JSON.parse(init.body) : null]);
    return { ok: true, status: 200, json: async () => ({ ok: true, result: 1 }) };
  }
  let r = fx.routes[path];
  if (r === undefined && path.startsWith("/api/budget?") && budgetNow) r = budgetNow;
  if (r === undefined && path.startsWith("/api/audit/status")) r = { ok: true };
  if (r === undefined) return { ok: false, status: 404, json: async () => ({ error: "not stubbed: " + path }) };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(r)) };
}
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} } });
const run = code => vm.runInContext(code, ctx);
const pause = () => new Promise(r => setTimeout(r, 30));
const fire = async (id, type, target) => { for (const f of el(id).listeners[type] || []) await f({ target, preventDefault() {} }); await pause(); };
const btn = (dataset, id = "") => ({ id, dataset, closest() { return this; } });
const out = {};
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await pause();
  const show = async (entity, as_at) => { run(`state.view = "budget"; state.entity = ${entity}; state.month = "${fx.month}"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} }; state.asAt = null`);
    el("bud").listeners = {}; el("bud").innerHTML = ""; await run("render()"); await pause(); return el("bud").innerHTML; };
  budgetNow = fx.budgets.mixed; out.mixed = await show(fx.vwa);
  await fire("bud", "click", btn({ budPrint: "budget" }, "bud-print")); out.print = el("bud").innerHTML;
  await fire("bud", "click", btn({}, "bud-print-back"));
  await fire("bud", "click", btn({ budPrint: "fund" }, "bud-fund")); out.fund = el("bud").innerHTML;
  await fire("bud", "click", btn({}, "bud-print-back"));
  const pair = (el("bud").innerHTML.match(/data-bud-link="(\d+:\d+)"/) || [])[1] || "0:0";
  posts.length = 0; await fire("bud", "click", btn({ budLink: pair })); out.link = posts.slice(); out.pair = pair;
  const addId = (el("bud").innerHTML.match(/<tr class="bud-noline"[\s\S]*?data-add-payment="(\d+)"/) || [])[1] || "0";
  posts.length = 0; await fire("bud", "click", btn({ addPayment: addId })); out.add = posts.slice(); out.addId = addId;
  budgetNow = fx.budgets.clean; out.clean = await show(fx.vwa);
  budgetNow = fx.budgets.worked; out.worked = await show(fx.vwc);
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
node = shutil.which("node")
o = None
if not node:
    print("SKIPPED the page checks: Node.js isn't installed")
else:
    res = subprocess.run([node, str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    o = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
    check("the page script ran", o is not None, res.stderr[-800:])
if o:
    money = lambda n: f"RM {n:,.2f}"
    page = o["mixed"]
    rows_html = re.findall(r'<tr class="bud-noline"[\s\S]*?</tr>', page)
    unl = page_view["unlined"]
    check("the page: each payment with no line is a marked row in its currency's table, with Add to budget",
          len(rows_html) == len(unl) and all('<span class="pill warn">No budget line</span>' in x and "data-add-payment=" in x for x in rows_html)
          and any("Overseas tool - test" in x for x in rows_html), (len(rows_html), len(unl)))
    check("...one paid with no amount recorded says so", any("Claim form - test" in x and "No amount recorded" in x for x in rows_html), rows_html[:3])
    check("...under the lines' total, what is still to pay with the payments that have no line, as the server counts it",
          "TOTAL of the lines" in page and f"Still to pay, with the payments that have no line: {money(page_view['totals']['MYR'])}" in page)
    ap = page_view["already_paid"]["MYR"]
    card = re.search(r'id="bud-paid-stat">[\s\S]*?</div>', page)
    check("...Already paid is the money actually paid, and says how many have no amount recorded",
          card and f'<b class="v">{money(ap["total"])}</b>' in card[0] and f"{ap['count']} payments on or before" in card[0]
          and "1 with no amount recorded is not in this figure" in card[0], card and card[0])
    folded = page[page.find('class="bud-paid-list"'):page.find('class="card bud-help"')]
    check("...and its list the same: part paid ones and those with no line said, no figure made up",
          "Water supply - test" in folded and "part paid · no budget line" in folded and "No amount recorded" in folded and "RM 1,500.00" in folded
          and "RM 1,550.00" not in folded, folded[:700])
    check("...Budget vs paid says which of its figures count the payments with no line", "Still to pay and Funds to request count the payments with no line too" in page)
    check("...with a typed line beside them it says plainly they are counted",
          page_view["typed_and_unlined"] and "Payments with no budget line are counted. If a typed line already covers one, link them or reduce the typed line." in page)
    check("...the pair that looks counted twice is warned of, with Link to line",
          page_view["double_counts"] and "Likely counted twice (same recurring payment)" in page and ">Link to line</button>" in page, page_view["double_counts"])
    want = o["pair"].split(":")
    check("...which links just that pair, only while the line is on no payment",
          o["link"] == [["PATCH", f"/api/budget/lines/{want[0]}", {"payment_id": int(want[1]), "if_unlinked": True}]], o["link"])
    check("...and a row's Add to budget adds its payment",
          o["add"] and o["add"][0][:2] == ["POST", "/api/budget/lines"] and o["add"][0][2]["payment_id"] == int(o["addId"]) > 0, o["add"])
    total = lambda html: re.findall(r'<td>TOTAL</td><td></td><td class="num">([\d,.]+)</td>', html)
    budgeted = round(sum(x["amount"] or 0 for x in page_view["lines"] if x["currency"] == "MYR")
                     + sum(x["budgeted"] or 0 for x in unl if x["currency"] == "MYR"), 2)
    check("the budget print lists the payments with no line too, marked, and its total counts them",
          "Pay Ilse - test (no budget line)" in o["print"] and "Claim form - test (no budget line)" in o["print"] and "No amount set" in o["print"]
          and total(o["print"])[0] == f"{budgeted:,.2f}", (total(o["print"]), budgeted))
    check("the fund request print lists what is still to pay, payments with no line too, and its total is Still to pay",
          "Pay Ilse - test (no budget line)" in o["fund"] and "Water supply - test" not in o["fund"] and "Claim form - test" not in o["fund"]
          and total(o["fund"]) == [f"{page_view['totals']['MYR']:,.2f}"] and f"Still to pay: <b>{money(page_view['totals']['MYR'])}</b>" in o["fund"],
          (total(o["fund"]), page_view["totals"]))
    amounts = [float(x.replace(",", "")) for x in re.findall(r'<td>\d+</td><td>[^<]*</td><td>[^<]*</td><td class="num">([\d,.]+)</td>', o["fund"])]
    check("...its rows adding up to it", round(sum(amounts), 2) == page_view["totals"]["MYR"], (amounts, page_view["totals"]))
    check("with no payment without a line there is no marked row and no warning",
          'class="bud-noline"' not in o["clean"] and "Likely counted twice" not in o["clean"] and "are counted. If a typed line" not in o["clean"]
          and "TOTAL of the lines" not in o["clean"] and "TOTAL" in o["clean"])
    check("a month with no stored budget still draws, with what was actually paid", "Still to pay after" in o["worked"] and "Pay Tamsin - test" in o["worked"]
          and 'id="bud-paid-stat"' in o["worked"])

shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\nbudget_unlined_test: all passed")
