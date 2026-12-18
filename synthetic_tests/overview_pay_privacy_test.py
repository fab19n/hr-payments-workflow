"""The Overview's privacy rule, tried every way (budget follow-up 2), on made-up records only: no figure on the Overview or in
Next up may be one person's pay, directly or by taking some of the figures shown from others.

Two made-up companies. The second is fixed (one unlined pay payment and a bill); the first is built again for each case:
  - how its pay is held: a month not set up, a payment with no budget line, a payment on a line, a line that lost its
    payment, and the two with the pay in another currency;
  - how far it is paid: not paid, part paid (a bank line linked), paid by the balance date, paid after it, and for a
    person's pay in two payments (a salary and an allowance, which nothing says are the same person);
  - the bills beside it: none, on lines, with no line, and a mix with a hand-typed line, a statutory payment and a bill
    in another currency.
For each case, on three days (so what is due soon, past due and nothing due are all tried), every figure the Overview
shows is collected: the Still to pay, excluding pay card, Due and overdue (per currency, overdue and soon), the Bank
card's balances and totals, the amounts in Next up's rows and the amounts in their words, and the companies added up as
the page adds them. Then every sum or difference of one, two or three of them is worked out: none may equal a pay payment, what is
left of one, or the pay of one person (a salary and an allowance together), or anyone's. The card's figure is also
checked to be exactly the bills' (the Budget's still to pay less the pay), the same whatever state the pay is in.

A payment retyped to pay after its line was made makes its line pay, so the pay stays out of every figure when the payment is removed or
the month is copied on; a line moved onto a pay payment becomes pay for good (a bill moved there by mistake is left out, a documented limit).

A line left with a type that is not pay under a payment that is pay (what code before round 4 left) is put right whenever the payment is deleted, by
each route that does it (Remove, Tidy up months, undoing the last bank line of a payment made from it, unlinking the SQL voucher a payment was made from,
stopping the recurring payment it came from), through budget.delete_payments, the one place a payment is deleted (the test reads the code to check).

A salary's line moved onto a bill's payment (or linked again after the payment was retyped, by the app's own link, or by next month's
copy) stays a salary's, so the bill is pay to all three and no figure is the salary.

The check is shown to find what it is for: the card as it was (the total with pay) less the bill Due and overdue shows
is the salary, and a statement whose only payment out is a salary shows it as the Bank card's money out (older than this
change, kept as a known limit).

Run: .venv\\Scripts\\python -m synthetic_tests.overview_pay_privacy_test
"""
import itertools
import json
import os
import re
import shutil
import sqlite3
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-ov-pay-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import budget, config, db, nextup, rulebook, overview as ov  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "PVA", "name": "Pellam Alder Sdn Bhd", "accounts": [
        {"label": "Alder main", "bank": "Sample Bank", "number": "000-801"},
        {"label": "Alder dollars", "bank": "Sample Bank", "number": "000-802", "currency": "USD"}]},
    {"code": "PVB", "name": "Pellam Birch Sdn Bhd", "accounts": [
        {"label": "Birch main", "bank": "Sample Bank", "number": "000-803"},
        {"label": "Birch dollars", "bank": "Sample Bank", "number": "000-804", "currency": "USD"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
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


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {(e["code"], a["currency"]): a["id"] for e in meta["entities"] for a in e["accounts"]}
CODE = {v: k for k, v in IDS.items()}
PVA, PVB = IDS["PVA"], IDS["PVB"]
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"
AT = day(10)
DAYS = [date.fromisoformat(day(d)) for d in (10, 13, 16)]
for e in (PVA, PVB):
    j("post", "/api/months/open", json={"entity_id": e, "month": M})

# the made-up amounts: none is the sum or difference of others in the lists below (the test would say so)
P1, P2, PB = 5123.45, 2048.76, 3300.33          # a salary, the same person's allowance, the other company's director's pay
BILL, LEVY, TYPED, DOLLARS, BBILL = 111.11, 222.22, 15.5, 77.07, 44.44
PART = 1200.0                                   # what a bank line took off the salary


def pay(eid, desc, cat, amount, due, paid=None, cur="MYR"):
    return j("post", "/api/payments", json={"entity_id": eid, "month": M, "description": desc, "category": cat, "amount": amount,
                                            "account_id": ACCT[(CODE[eid], cur)], "due_date": day(due),
                                            "paid_date": day(paid) if paid else None})["id"]


def statement(eid, linked=None, extra=()):
    """A made-up statement of the company's ringgit account: a debit and a credit nobody explained, with a bank line taking
    part of a payment (linked: (payment id, amount)) and any extra lines (day, amount, payment id)."""
    sid = write("a statement", ("INSERT INTO statements (account_id, month, statement_date, opening, closing, imported_at, check_ok) "
                                "VALUES (?, ?, ?, 20000.5, 0, ?, 1)", (ACCT[(CODE[eid], "MYR")], M, day(28), db.now())))[0]
    lines = [(3, -97.77, None, "unmatched"), (5, 9000.01, None, "unmatched")] + [(d, a, p, "matched") for d, a, p in extra]
    if linked:
        lines.append((8, -linked[1], linked[0], "matched"))
    lines.sort(key=lambda x: x[0])
    bal = 20000.5
    stmts = []
    for n, (d, amt, pid, status) in enumerate(lines, 1):
        bal = round(bal + amt, 2)
        stmts.append(("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status) "
                      "VALUES (?, ?, ?, 'TRANSFER TEST', ?, ?, ?, ?)", (sid, n, day(d), amt, bal, pid, status)))
    write("its lines", *stmts, ("UPDATE statements SET closing = ? WHERE id = ?", (bal, sid)))


def wipe(eid):
    write("a company emptied", ("DELETE FROM statement_lines WHERE statement_id IN (SELECT s.id FROM statements s JOIN accounts a ON a.id = s.account_id "
                                "WHERE a.entity_id = ?)", (eid,)),
          ("DELETE FROM statements WHERE account_id IN (SELECT id FROM accounts WHERE entity_id = ?)", (eid,)),
          ("DELETE FROM budget_lines WHERE entity_id = ?", (eid,)), ("DELETE FROM budgets WHERE entity_id = ?", (eid,)),
          ("DELETE FROM payments WHERE entity_id = ?", (eid,)))


STRUCTURES = ("unset", "unlined", "line", "lost", "usd_unlined", "usd_line")
BILLS = ("none", "lined", "unlined", "mixed")
# what the card must give for each set of bills: ringgit bills and statutory payments only, a typed line with no type counted as other
EXPECT = {"none": 0, "lined": BILL, "unlined": round(BILL + LEVY, 2), "mixed": round(BILL + LEVY + TYPED, 2)}


def build(structure, state, bills, second=False):
    """PVA emptied, then its pay held as structure says, in the state given (unpaid, part, paid by the balance date, or paid after it),
    beside the bills. Returns the pay amounts still to pay (what is left of each) and the pay amounts."""
    wipe(PVA)
    cur = "USD" if structure.startswith("usd") else "MYR"
    paid = {"unpaid": None, "part": None, "paid": 9, "late": 11}[state]
    stored = structure != "unset"
    # a bill paid long ago, so a month with a stored budget has a line to set up from whichever way the rest is held
    pay(PVA, "Old bill - test", "utility", 10.1, 2, paid=2)
    pays = []

    def pay_payments():
        out = [pay(PVA, "Pay Aldous - test", "salary", P1, 13, paid=paid, cur=cur)]
        if second:
            out.append(pay(PVA, "Allowance Aldous - test", "director", P2, 13, paid=paid, cur=cur))
        return out

    def bills_before():
        if bills in ("lined", "mixed"):
            pay(PVA, "Water for A - test", "utility", BILL, 13)

    def bills_after():
        if bills == "unlined":
            pay(PVA, "Water for A - test", "utility", BILL, 13)
        if bills in ("unlined", "mixed"):
            pay(PVA, "Levy for A - test", "statutory", LEVY, 14)
        if bills == "mixed":
            pay(PVA, "Dollar bill - test", "utility", DOLLARS, 14, cur="USD")
            if stored:
                j("post", "/api/budget/lines", json={"entity_id": PVA, "month": M, "description": "Sundry - test", "amount": TYPED})

    if structure in ("unset", "line", "lost", "usd_line"):
        pays = pay_payments()
    bills_before()
    if stored:
        j("post", "/api/budget/setup", json={"entity_id": PVA, "month": M})
        j("post", "/api/budget/header", json={"entity_id": PVA, "month": M, "balance": 100, "as_at": AT})
    if structure in ("unlined", "usd_unlined"):
        pays = pay_payments()
    bills_after()
    if structure == "lost":  # the salary's line stays, with the type it was made with, and loses its payment
        for ln in j("get", f"/api/budget?entity={PVA}&month={M}")["lines"]:
            if ln["payment_id"] in pays:
                j("patch", f"/api/budget/lines/{ln['id']}", json={"payment_id": None})
        for pid in pays:
            j("delete", f"/api/payments/{pid}")
    if state == "part" and pays:
        statement(PVA, linked=(pays[0], PART))
    else:
        statement(PVA)
    left = [P1 - (PART if state == "part" else 0)] + ([P2] if second else [])
    # the case is what it says: the Budget's own rows have the pay still to pay as stated (nothing once paid by the date)
    with db.connect() as con:
        rows, _ = budget.rows_as_at(con, PVA, M, AT)
    got = round(sum(r["net"] or 0 for r in rows if r["pay_type"] and r["currency"] == cur), 2)
    want = 0 if state == "paid" else round(sum(left), 2)
    assert got == want, (structure, state, bills, got, want)
    return left, [P1] + ([P2] if second else [])


def amounts_in(text):
    return [float(m.replace(",", "")) for m in re.findall(r"\d[\d,]*\.\d\d", text or "")]


def figures(con, today, scope=None, mon=None):
    """Every figure the Overview shows for the companies in view on the day (the cards for month mon, default this one): {label: value},
    the companies added up too."""
    figs = {}

    def put(label, v):
        if v is not None:
            figs[label] = round(float(v), 2)
    sums = {}
    for name in ("funds", "due", "bank"):
        card = ov.card(con, name, mon or M, scope, today)
        for co in card["companies"]:
            code = co["code"]
            if name == "funds" and co.get("set_up"):
                put(f"still to pay excluding pay {code}", co["bills_to_pay"])
                sums["funds"] = round(sums.get("funds", 0) + co["bills_to_pay"], 2)
            if name == "due":
                for box in ("overdue", "soon"):
                    for cur, v in co[box]["sums"].items():
                        put(f"due {box} {cur} {code}", v)
                        sums[f"due {box} {cur}"] = round(sums.get(f"due {box} {cur}", 0) + v, 2)
            if name == "bank" and co.get("accounts"):
                for a in co["accounts"]:
                    put(f"bank {a['label']} balance", a["balance"])
                for cur, t in co["totals"].items():
                    for k in ("balance", "in", "out"):
                        put(f"bank {code} {cur} {k}", t[k])
                        sums[f"bank {cur} {k}"] = round(sums.get(f"bank {cur} {k}", 0) + t[k], 2)
    for k, v in sums.items():
        put(f"all companies {k}", v)
    for r in nextup.items(con, today, scope):
        put(f"next up amount {r['key']}", r["amount"])
        for i, v in enumerate(amounts_in(r["text"])):
            put(f"next up words {r['key']} #{i}", v)
    up = nextup.upcoming(con, today, scope)
    for i, v in enumerate(amounts_in(up["text"] if up else "")):
        put(f"next up upcoming #{i}", v)
    return figs


def subset_sums(values):
    return {round(sum(c), 2) for n in range(1, len(values) + 1) for c in itertools.combinations(values, n)}


def leaks(figs, forbidden, upto=3):
    """Every way of adding and taking away up to three of the figures that gives a forbidden amount (as a positive or a negative)."""
    found = []
    items = [(k, v) for k, v in figs.items() if v]
    for n in range(1, upto + 1):
        for chosen in itertools.combinations(items, n):
            for signs in itertools.product((1, -1), repeat=n):
                if signs[0] < 0:
                    continue
                total = round(sum(s * v for s, (_, v) in zip(signs, chosen)), 2)
                if any(abs(abs(total) - f) < 0.005 for f in forbidden):
                    found.append([("+" if s > 0 else "-") + k for s, (k, _) in zip(signs, chosen)] + [total])
    return found


# ---------- PVB, fixed: a director's pay with no line beside a bill, on every run ----------
pay(PVB, "Old bill B - test", "utility", 10.1, 2, paid=2)
j("post", "/api/budget/setup", json={"entity_id": PVB, "month": M})
j("post", "/api/budget/header", json={"entity_id": PVB, "month": M, "balance": 100, "as_at": AT})
pay(PVB, "Pay Bellamy - test", "director", PB, 13)
pay(PVB, "Gas for B - test", "utility", BBILL, 13)
statement(PVB)

# ---------- every way ----------
cases = [(s, st, b) for s in STRUCTURES for st in ("unpaid", "part", "paid", "late") for b in BILLS
         if not (s == "lost" and st != "unpaid") and not (s.startswith("usd") and st == "part")]
results = {}
for structure, state, bills in cases:
    left, full = build(structure, state, bills)
    forbidden = subset_sums(full + [PB]) | subset_sums(left + [PB]) | {P1, P2, PB, round(P1 - PART, 2)}
    cur = "USD" if structure.startswith("usd") else "MYR"
    found = {}
    with db.connect() as con:
        for today in DAYS:
            for scope in (None, PVA):
                got = leaks(figures(con, today, scope), forbidden)
                if got:
                    found[f"{today.day} {'all' if scope is None else 'PVA'}"] = got[:2]
        card = ov.card(con, "funds", M, PVA, DAYS[0])["companies"][0]
        want = EXPECT[bills] if structure != "unset" or bills != "mixed" else round(BILL + LEVY, 2)  # a typed line needs a stored budget
    results.setdefault((structure, state), []).append((bills, found, card["bills_to_pay"], want))
for (structure, state), rows in results.items():
    leaked = {b: f for b, f, _, _ in rows if f}
    wrong = [(b, got, want) for b, _, got, want in rows if got != want]
    check(f"pay {structure.replace('_', ' ')}, {state}, beside every set of bills: no sum or difference of up to three figures shown is a pay "
          f"or a person's pay, and the card is the bills' figure", not leaked and not wrong, (leaked, wrong))

# a person's pay in two payments (a salary and an allowance), whichever way held and paid
for structure in ("unset", "unlined", "line"):
    for state in ("unpaid", "part", "paid"):
        found, wrong = {}, []
        for bills in BILLS:
            left, full = build(structure, state, bills, second=True)
            forbidden = subset_sums(full + [PB]) | subset_sums(left + [PB]) | {round(P1 + P2 - (PART if state == "part" else 0), 2)}
            with db.connect() as con:
                for today in DAYS:
                    for scope in (None, PVA):
                        got = leaks(figures(con, today, scope), forbidden)
                        if got:
                            found[f"{bills} {today.day} {scope}"] = got[:2]
                got = ov.card(con, "funds", M, PVA, DAYS[0])["companies"][0]["bills_to_pay"]
            want = EXPECT[bills] if structure != "unset" or bills != "mixed" else round(BILL + LEVY, 2)
            if got != want:
                wrong.append((bills, got, want))
        check(f"one person's salary and allowance (two payments), {structure}, {state}: no figure or sum of up to three is either or both, the card the bills' only",
              not found and not wrong, (found, wrong))

# nothing to pay at all, and pay that is not on the budget at all: the card is still there, at 0
build("unlined", "paid", "none")
with db.connect() as con:
    check("with no pay and no bills to pay the card gives 0, not nothing", ov.card(con, "funds", M, PVA, DAYS[0])["companies"][0]["bills_to_pay"] == 0)

# ---------- the card does not move with the pay ----------
by_state = {}
for state in ("unpaid", "part", "paid", "late"):
    build("unlined", state, "mixed")
    with db.connect() as con:
        by_state[state] = ov.card(con, "funds", M, PVA, DAYS[0])["companies"][0]
check("the card is the same figure in every state of the pay (not paid, part paid, paid by the date, paid after it)",
      len({json.dumps(v, sort_keys=True) for v in by_state.values()}) == 1 and by_state["unpaid"]["bills_to_pay"] == EXPECT["mixed"], by_state)
with db.connect() as con:
    two = ov.card(con, "funds", M, None, DAYS[0])["companies"]
    one = [ov.card(con, "funds", M, e, DAYS[0])["companies"][0] for e in (PVA, PVB)]
check("with All companies each company's figure is its own, the page adding them: the same as asking for each alone",
      [x["bills_to_pay"] for x in two] == [x["bills_to_pay"] for x in one] and one[1]["bills_to_pay"] == BBILL, (two, one))
check("...a month not set up is as it was: its words, no figure", ov.card(db.connect(), "funds", db.shift_month(M, 3), PVA, DAYS[0])["companies"][0]
      == {"entity_id": PVA, "code": "PVA", "kind": "sql", "kind_label": "Kept in SQL Account", "empty": f"{db.month_label(db.shift_month(M, 3))} isn't set up yet: set it up on the Monthly checklist to see what is still to pay",
         "set_up": False})

# ---------- a payment whose own month's rule says pay, on the line of a month whose rule says it is not ----------
# Due and overdue and Next up decide by the payment's own month (its documents' set then in force), the budget by its own: a salary
# payment moved to the month before, on this month's line, where the rule changed. The card must leave it out as they do.
PREV = db.shift_month(M, -1)
salary_set = next(x for x in rulebook.get(db.connect()).sets if x["payment_type"] == "salary" and x["entity_id"] is None)
with_slip = json.dumps(salary_set["docs"])
without_slip = json.dumps([d for d in salary_set["docs"] if d != "payslip"])
wipe(PVA)
pay(PVA, "Old bill - test", "utility", 10.1, 2, paid=2)
moved_pay = pay(PVA, "Pay Aldous - test", "salary", P1, 13)
bill_now = pay(PVA, "Water for A - test", "utility", BILL, 13)
j("post", "/api/budget/setup", json={"entity_id": PVA, "month": M})
j("post", "/api/budget/header", json={"entity_id": PVA, "month": M, "balance": 100, "as_at": AT})
write("the salary's documents ask for no payslip from this month on",
      ("UPDATE required_sets SET to_month = ? WHERE payment_type = 'salary' AND entity_id IS NULL AND to_month IS NULL", (M,)),
      ("INSERT INTO required_sets (payment_type, entity_id, from_month, to_month, docs) VALUES ('salary', NULL, ?, NULL, ?)", (M, without_slip)))
write("the salary payment moved to the month before, still on this month's line", ("UPDATE payments SET month = ? WHERE id = ?", (PREV, moved_pay)))
with db.connect() as con:
    rows, _ = budget.rows_as_at(con, PVA, M, AT)
    R = rulebook.get(con)
    row = next(r for r in rows if r["payment_id"] == moved_pay)
    due = ov.card(con, "due", M, PVA, DAYS[0])["companies"][0]
    card = ov.card(con, "funds", M, PVA, DAYS[0])["companies"][0]
    figs = figures(con, DAYS[0], PVA)
check("a payment moved to a month where its type is pay, on the line of a month where it is not: the budget's row is not marked pay, Due and overdue counts it as pay",
      row["pay_type"] is False and R.pay_type("salary", PREV, PVA) and not R.pay_type("salary", M, PVA)
      and (due["overdue"]["pay_n"], due["soon"]["pay_n"]) == (0, 1) and due["soon"]["sums"] == {"MYR": BILL}, (row["pay_type"], due))
check("...and the card leaves it out as Due and overdue does: just the bill, and no figure less the bill is the salary",
      card["bills_to_pay"] == BILL and not leaks(figs, {P1, round(P1 + BILL, 2), PB, round(P1 + PB, 2)}), (card, figs))
write("the salary's documents as they were",
      ("DELETE FROM required_sets WHERE payment_type = 'salary' AND entity_id IS NULL AND from_month = ?", (M,)),
      ("UPDATE required_sets SET to_month = NULL WHERE payment_type = 'salary' AND entity_id IS NULL AND to_month = ?", (M,)))
with db.connect() as con:
    check("...(the salary's documents put back as they were)",
          json.dumps(next(x for x in rulebook.get(con).sets if x["payment_type"] == "salary" and x["entity_id"] is None)["docs"]) == with_slip)

# ---------- a payment's type edited after the month was set up ----------
# The line keeps a pay type it was made with (a bill retyped to pay gives its line that type: budget.keep_pay_type). The card, Due and overdue and Next up must all leave out exactly the same payments
# (budget.is_pay_payment: its own type, or the type its line was made with), or their figure less the card's is the pay: a salary
# retyped to a type that is not pay (the card left it out through its line's old type, while Due and overdue and Next up still
# added it up), and a bill retyped to pay.
def retyped(first, second, kind, forbidden):
    """PVA with a salary and a bill on lines in a stored budget, then each given a new type (first: the salary's, second: the bill's)."""
    wipe(PVA)
    pay(PVA, "Old bill - test", "utility", 10.1, 2, paid=2)
    sal = pay(PVA, "Pay Aldous - test", "salary", P1, 13)
    bill = pay(PVA, "Water for A - test", "utility", BILL, 13)
    j("post", "/api/budget/setup", json={"entity_id": PVA, "month": M})
    j("post", "/api/budget/header", json={"entity_id": PVA, "month": M, "balance": 100, "as_at": AT})
    statement(PVA)
    for pid, cat in ((sal, first), (bill, second)):
        if cat:
            j("patch", f"/api/payments/{pid}", json={"category": cat})
    stored = {r["payment_id"]: r["category"] for r in q("SELECT payment_id, category FROM budget_lines WHERE entity_id = ?", (PVA,))}
    assert stored[sal] == "salary" and stored[bill] == (second or "utility"), (kind, stored)  # a line keeps a pay type; a bill retyped to pay gives its line that type
    found, got = {}, None
    with db.connect() as con:
        for today in DAYS:
            for scope in (None, PVA):
                hit = leaks(figures(con, today, scope), forbidden)
                if hit:
                    found[f"{today.day} {'all' if scope is None else 'PVA'}"] = hit[:2]
        got = ov.card(con, "funds", M, PVA, DAYS[0])["companies"][0]["bills_to_pay"]
        due = ov.card(con, "due", M, PVA, DAYS[0])["companies"][0]["soon"]
    return got, due, found


got, due, found = retyped("other", None, "salary retyped to other", {P1, PB, round(P1 + PB, 2)})
check("a salary on a line retyped to 'other' after set-up: its line was made with a salary, so it stays pay in Due and overdue (counted, no amount) and in the card, which is the bill alone",
      due["pay_n"] == 1 and due["sums"] == {"MYR": BILL} and got == BILL, (due, got))
check("...and no sum or difference of up to three figures shown is that salary (the card less Due and overdue or Next up was the salary)",
      not found, found)
got, due, found = retyped(None, "director", "bill retyped to pay", {P1, BILL, round(P1 + BILL, 2), PB, round(P1 + PB, 2)})
check("a bill on a line retyped to a pay type after set-up: Due and overdue counts it as pay (no amount), and the card leaves it out, so the card is 0",
      due["pay_n"] == 2 and due["sums"] == {} and got == 0, (due, got))
check("...and no sum or difference of up to three figures shown is the salary, that bill or both", not found, found)
got, due, found = retyped("other", "director", "both retyped", {P1, BILL, round(P1 + BILL, 2), PB, round(BILL + PB, 2)})
check("a salary retyped to 'other' and a bill retyped to pay at once: both are pay to Due and overdue and to the card, which gives 0 and no amount",
      due["pay_n"] == 2 and due["sums"] == {} and got == 0 and not found, (due, got, found))
rows = nextup.items(db.connect(), DAYS[0], PVA)
check("...and Next up has no amount or name for either (one row counting both payments, no amount)",
      not any(r["amount"] for r in rows if r["rule"] == 5) and not any("Aldous" in r["text"] or "Water" in r["text"] for r in rows if r["rule"] == 5)
      and any(r["rule"] == 5 and "(2 payments)" in r["text"] for r in rows), [r["text"] for r in rows])

# ---------- the other way round: a payment in a month where its type is not pay, on the line of a month where it is ----------
# The salary's documents asked for no payslip before this month; this month's line was made with a salary. Due and overdue and the card
# must both count the payment as pay (its line was made with pay), not one of them.
write("the salary's documents asked for no payslip before this month",
      ("UPDATE required_sets SET from_month = ? WHERE payment_type = 'salary' AND entity_id IS NULL AND to_month IS NULL", (M,)),
      ("INSERT INTO required_sets (payment_type, entity_id, from_month, to_month, docs) VALUES ('salary', NULL, ?, ?, ?)", (salary_set["from_month"], M, without_slip)))
wipe(PVA)
pay(PVA, "Old bill - test", "utility", 10.1, 2, paid=2)
back_pay = pay(PVA, "Pay Aldous - test", "salary", P1, 13)
pay(PVA, "Water for A - test", "utility", BILL, 13)
j("post", "/api/budget/setup", json={"entity_id": PVA, "month": M})
j("post", "/api/budget/header", json={"entity_id": PVA, "month": M, "balance": 100, "as_at": AT})
statement(PVA)
write("the salary payment moved to the month before, still on this month's line", ("UPDATE payments SET month = ? WHERE id = ?", (PREV, back_pay)))
with db.connect() as con:
    R = rulebook.get(con)
    pay_row = con.execute("SELECT * FROM payments WHERE id = ?", (back_pay,)).fetchone()
    due = ov.card(con, "due", M, PVA, DAYS[0])["companies"][0]
    card = ov.card(con, "funds", M, PVA, DAYS[0])["companies"][0]
    figs = figures(con, DAYS[0], PVA)
check("a payment whose own month's rule says it is not pay, on a line made with a salary: pay to Due and overdue and the card (budget.is_pay_payment)",
      not R.pay_type("salary", PREV, PVA) and R.pay_type("salary", M, PVA) and budget.is_pay_payment(con, R, pay_row)
      and (due["overdue"]["pay_n"], due["soon"]["pay_n"]) == (0, 1) and due["soon"]["sums"] == {"MYR": BILL} and card["bills_to_pay"] == BILL
      and not leaks(figs, {P1, round(P1 + BILL, 2), PB, round(P1 + PB, 2)}), (due, card, figs))
write("the salary's documents as they were",
      ("DELETE FROM required_sets WHERE payment_type = 'salary' AND entity_id IS NULL AND to_month = ?", (M,)),
      ("UPDATE required_sets SET from_month = ? WHERE payment_type = 'salary' AND entity_id IS NULL AND to_month IS NULL", (salary_set["from_month"],)))
with db.connect() as con:
    check("...(the salary's documents put back as they were)",
          [(x["from_month"], x["to_month"], json.dumps(x["docs"])) for x in rulebook.get(con).sets if x["payment_type"] == "salary" and x["entity_id"] is None]
          == [(salary_set["from_month"], salary_set["to_month"], with_slip)])

# ---------- a line made with pay, linked to a payment that is not pay ----------
# A line keeps the type it was made with (a pay type) when it is linked to a payment of another type: its amount stays that person's
# pay, so the payment is pay to the card, Due and overdue and Next up alike (budget.is_pay_payment goes by the line's type too). Before,
# the line took the payment's type, so the salary's figure was a bill's: the card gave it, Due and overdue showed it as a bill and Next up
# named the bill with it, and the card less the bill's own amount was the salary.
def pay_line_case(how):
    """PVA with a salary on a line, a bill and an old bill; then the salary's line is moved onto the bill's payment (how: 'moved', its own
    line deleted first), and, for 'gone', that payment deleted afterwards. Returns the line, the bill's payment and what is found."""
    wipe(PVA)
    pay(PVA, "Old bill - test", "utility", 10.1, 2, paid=2)
    sal = pay(PVA, "Pay Aldous - test", "salary", P1, 13)
    bill = pay(PVA, "Water for A - test", "utility", BILL, 13)
    j("post", "/api/budget/setup", json={"entity_id": PVA, "month": M})
    j("post", "/api/budget/header", json={"entity_id": PVA, "month": M, "balance": 100, "as_at": AT})
    statement(PVA)
    on = {r["payment_id"]: r["id"] for r in q("SELECT id, payment_id FROM budget_lines WHERE entity_id = ?", (PVA,))}
    j("post", "/api/budget/lines/delete", json={"ids": [on[bill]]})
    j("patch", f"/api/budget/lines/{on[sal]}", json={"payment_id": bill})
    if how == "gone":
        j("delete", f"/api/payments/{bill}")
    found = {}
    with db.connect() as con:
        for today in DAYS:
            for scope in (None, PVA):
                hit = leaks(figures(con, today, scope), {P1, round(P1 + BILL, 2), PB, round(P1 + PB, 2)})
                if hit:
                    found[f"{today.day} {'all' if scope is None else 'PVA'}"] = hit[:2]
    return on[sal], bill, found


for how in ("moved", "gone"):
    line_id, bill_id, found = pay_line_case(how)
    with db.connect() as con:
        card = ov.card(con, "funds", M, PVA, DAYS[0])["companies"][0]["bills_to_pay"]
        due = ov.card(con, "due", M, PVA, DAYS[0])["companies"][0]["soon"]
        rows = nextup.items(con, DAYS[0], PVA)
    check(f"a salary's line moved onto a bill's payment{' and that payment deleted' if how == 'gone' else ''}: the line stays a salary's, "
          f"and no figure shown is the salary (the card gave it, and the card less the bill was it)",
          q("SELECT category FROM budget_lines WHERE id = ?", (line_id,))[0]["category"] == "salary" and card == 0 and not found,
          (q("SELECT category FROM budget_lines WHERE id = ?", (line_id,)), card, found))
    if how == "moved":
        check("...the payment is pay to Due and overdue and Next up too, as the salary's own payment is: both counted with no amount, and neither named",
              due["pay_n"] == 2 and due["sums"] == {} and not any("Water" in r["text"] or f"{P1:,.2f}" in r["text"] for r in rows), (due, [r["text"] for r in rows]))

# Linked again to its own payment after that was retyped (the page's Payment box sends the same payment again): the line keeps its type.
wipe(PVA)
pay(PVA, "Old bill - test", "utility", 10.1, 2, paid=2)
sal = pay(PVA, "Pay Aldous - test", "salary", P1, 13)
pay(PVA, "Water for A - test", "utility", BILL, 13)
j("post", "/api/budget/setup", json={"entity_id": PVA, "month": M})
j("post", "/api/budget/header", json={"entity_id": PVA, "month": M, "balance": 100, "as_at": AT})
statement(PVA)
j("patch", f"/api/payments/{sal}", json={"category": "other"})
line_id = next(r["id"] for r in q("SELECT id, payment_id FROM budget_lines WHERE entity_id = ?", (PVA,)) if r["payment_id"] == sal)
j("patch", f"/api/budget/lines/{line_id}", json={"payment_id": sal})
with db.connect() as con:
    card = ov.card(con, "funds", M, PVA, DAYS[0])["companies"][0]["bills_to_pay"]
    figs = figures(con, DAYS[0], PVA)
check("a retyped salary linked again to its own payment (the same payment sent again): the line keeps the type it was made with, and the card is the bill alone",
      q("SELECT category FROM budget_lines WHERE id = ?", (line_id,))[0]["category"] == "salary" and card == BILL
      and not leaks(figs, {P1, round(P1 + BILL, 2), PB, round(P1 + PB, 2)}), (q("SELECT category FROM budget_lines WHERE id = ?", (line_id,)), card, figs))

# The app's own link (a payment added after the line lost its own) and next month's copy do the same.
wipe(PVA)
pay(PVA, "Old bill - test", "utility", 10.1, 2, paid=2)
sal = pay(PVA, "Pay Aldous - test", "salary", P1, 13)
pay(PVA, "Water for A - test", "utility", BILL, 13)
j("post", "/api/budget/setup", json={"entity_id": PVA, "month": M})
j("post", "/api/budget/header", json={"entity_id": PVA, "month": M, "balance": 100, "as_at": AT})
statement(PVA)
line_id = next(r["id"] for r in q("SELECT id, payment_id FROM budget_lines WHERE entity_id = ?", (PVA,)) if r["payment_id"] == sal)
j("delete", f"/api/payments/{sal}")  # the salary's line stays, with no payment
claim = pay(PVA, "Pay Aldous - test", "claim", 20.2, 13)  # a payment added since, of a type that is not pay, with the line's words
con = db.connect()
con.arm("user", "test: the app links the month's lines to payments added since")
budget.link_new(con, PVA, M)
con.commit()
con.disarm()
con.close()
with db.connect() as con:
    card = ov.card(con, "funds", M, PVA, DAYS[0])["companies"][0]["bills_to_pay"]
    figs = figures(con, DAYS[0], PVA)
mine = q("SELECT category, payment_id FROM budget_lines WHERE id = ?", (line_id,))[0]
check("the app's own link of a salary's line to a payment of another type added later: the line stays a salary's, and no figure shown is the salary",
      mine == {"category": "salary", "payment_id": claim} and card == BILL and not leaks(figs, {P1, round(P1 + BILL, 2), PB, round(P1 + PB, 2)}), (mine, card, figs))
NEXT = db.shift_month(M, 1)
pay_next = j("post", "/api/payments", json={"entity_id": PVA, "month": NEXT, "description": "Pay Aldous - test", "category": "claim", "amount": 20.2,
                                            "account_id": ACCT[("PVA", "MYR")], "due_date": f"{NEXT}-13"})["id"]
j("post", "/api/budget/setup", json={"entity_id": PVA, "month": NEXT})
copied = q("SELECT category, payment_id FROM budget_lines WHERE entity_id = ? AND month = ? AND amount = ?", (PVA, NEXT, P1))
with db.connect() as con:
    rows, _ = budget.rows_as_at(con, PVA, NEXT, f"{NEXT}-10")
    left = budget.to_pay_without_pay(con, PVA, rows)
check("next month's copy of a salary's line matched to a payment of another type: the copy stays a salary's, and its figure is not in the card (only the two bills copied are)",
      copied == [{"category": "salary", "payment_id": pay_next}] and left == round(10.1 + BILL, 2), (copied, left))  # the two bills copied

# ---------- a payment retyped to pay after its line was made, and every way the line goes on from there ----------
# Rule: a pay amount never sits on a type that is not pay, so it is out of the card, Due and overdue and Next up whatever happens to its
# payment afterwards (removed, month copied on, line taken off it). A payment retyped from 'other' to a salary makes its line a salary's
# (budget.keep_pay_type); a line copied on carries what its payment is treated as (budget._carried_category); a line linked to a pay
# payment takes its type (budget._linked_category). A type is never kept on a pay payment that is not pay (an earlier round did, and the
# salary's figure showed once the payment went: the card less Due and overdue was the salary).
NEXT_DAYS = [date.fromisoformat(f"{NEXT}-{d:02d}") for d in (10, 16)]
FORB = {P1, round(P1 + BILL, 2)}


def mpay(eid, mon, desc, cat, amount, due, cur="MYR"):
    return j("post", "/api/payments", json={"entity_id": eid, "month": mon, "description": desc, "category": cat, "amount": amount,
                                            "account_id": ACCT[(CODE[eid], cur)], "due_date": f"{mon}-{due:02d}"})["id"]


def cat_of(lid):
    return q("SELECT category FROM budget_lines WHERE id = ?", (lid,))[0]["category"]


def seen(eid, mon):
    """(the card's figure, Due and overdue's amounts per currency, every leak of up to three figures) for the company and month."""
    days, found = (NEXT_DAYS if mon == NEXT else DAYS), {}
    with db.connect() as con:
        for today in days:
            for scope in (None, eid):
                hit = leaks(figures(con, today, scope, mon), FORB)
                if hit:
                    found[f"{today.day} {'all' if scope is None else 'one'}"] = hit[:2]
        card = ov.card(con, "funds", mon, eid, days[0])["companies"][0]["bills_to_pay"]
        due = ov.card(con, "due", mon, eid, days[0])["companies"][0]
    sums = {}
    for box in ("overdue", "soon"):
        for cur, v in due[box]["sums"].items():
            sums[cur] = round(sums.get(cur, 0) + v, 2)
    return card, sums, found


def retype_case(eid, how, cur="MYR"):
    """The company with a person's pay typed 'other' and a water bill on lines of a stored budget, the payment then retyped to a salary;
    then (how) the payment removed ('removed'), the month copied to the next with a salary payment matching that is then removed
    ('matched'), the month copied to the next with no payment ('unmatched'), the line taken off its payment ('unlinked'); a 'legacy_'
    case first sets the line back to the type it would have had before the retype was followed. Returns the line (in the month looked
    at) and what is seen."""
    wipe(PVA)
    wipe(PVB)
    sal = pay(eid, "Pay Aldous - test", "other", P1, 13, cur=cur)
    pay(eid, "Water for A - test", "utility", BILL, 13, cur=cur)
    j("post", "/api/budget/setup", json={"entity_id": eid, "month": M})
    j("post", "/api/budget/header", json={"entity_id": eid, "month": M, "balance": 100, "as_at": AT})
    statement(eid)
    j("patch", f"/api/payments/{sal}", json={"category": "salary"})
    line = q("SELECT id FROM budget_lines WHERE payment_id = ?", (sal,))[0]["id"]
    if how.startswith("legacy_"):
        write("a line made while its payment was not pay, left as it was", ("UPDATE budget_lines SET category = 'other' WHERE id = ?", (line,)))
    kind = how.replace("legacy_", "")
    mon = M
    if kind == "removed":
        j("delete", f"/api/payments/{sal}")
    elif kind == "unlinked":
        j("patch", f"/api/budget/lines/{line}", json={"payment_id": None})
    else:
        mon = NEXT
        if kind == "matched":
            nsal = mpay(eid, NEXT, "Pay Aldous - test", "salary", P1, 13, cur=cur)
            mpay(eid, NEXT, "Water for A - test", "utility", BILL, 13, cur=cur)
        c.post(BASE + "/api/months/open", headers=H, json={"entity_id": eid, "month": NEXT})  # the Overview gives a month that is open
        j("post", "/api/budget/setup", json={"entity_id": eid, "month": NEXT})
        j("post", "/api/budget/header", json={"entity_id": eid, "month": NEXT, "balance": 100, "as_at": f"{NEXT}-10"})
        line = q("SELECT id FROM budget_lines WHERE entity_id = ? AND month = ? AND amount = ?", (eid, NEXT, P1))[0]["id"]
        if kind == "matched":
            j("delete", f"/api/payments/{nsal}")
    return line, seen(eid, mon)


for eid, cur in ((PVA, "MYR"), (PVB, "MYR"), (PVA, "USD")):
    where = f"{'second company' if eid == PVB else 'first company'}{', in dollars' if cur == 'USD' else ''}"
    want_card = BILL if cur == "MYR" else 0   # the card gives ringgit only
    line, (card, sums, found) = retype_case(eid, "removed", cur)
    check(f"a payment retyped from 'other' to a salary, then removed ({where}): its line is a salary's, so the card is the bill alone (card less Due "
          f"and overdue was the salary) and no figure shown is the pay", cat_of(line) == "salary" and card == want_card and sums.get(cur, BILL) == BILL and not found,
          (cat_of(line), card, sums, found))
    line, (card, sums, found) = retype_case(eid, "matched", cur)
    check(f"...the month copied to one with a salary payment that is then removed ({where}): the copy is a salary's line, the card is the bill alone "
          f"(Due and overdue has this month's water bill and last month's, still unpaid), and no figure shown is the pay",
          cat_of(line) == "salary" and card == want_card and sums.get(cur) == round(2 * BILL, 2) and not found,
          (cat_of(line), card, sums, found))
    line, (card, sums, found) = retype_case(eid, "unmatched", cur)
    check(f"...the month copied to one with no payment ({where}): the copy is a salary's line and the card is the bill alone",
          cat_of(line) == "salary" and card == want_card and not found, (cat_of(line), card, sums, found))
for eid in (PVA, PVB):
    for how in ("legacy_unmatched", "legacy_matched", "legacy_unlinked"):
        line, (card, sums, found) = retype_case(eid, how)
        check(f"a line left with a type that is not pay under a payment that is pay now ({'second' if eid == PVB else 'first'} company, {how.replace('legacy_', '')}): "
              f"it is a salary's line once copied on with its payment's type, or taken off its payment, and the card is the bill alone",
              cat_of(line) == "salary" and card == BILL and not found, (cat_of(line), card, sums, found))

# ---------- a line left with a type that is not pay under a payment that is pay (data made before round 4), and every way a payment is deleted ----------
# Rule: the pay stays out of the card, Due and overdue and Next up when its payment is deleted, by whichever route. budget_lines.payment_id is ON
# DELETE SET NULL, so the line's stored type is all that is left of the payment, and budget.delete_payments (the one place a payment is deleted)
# puts it right first. The state older code left is made by direct writes: the payment a salary, its line still 'other'.
PRIOR = db.shift_month(M, -1)
ctx = {}


def legacy_world(eid, mon, cur="MYR", make=None):
    """A person's pay (made by make(eid, mon, cur) when it is made another way than by hand, typed 'other') and a water bill on lines of a stored
    budget for the month; then the payment a salary and its line 'other' by direct writes, as older code left it. Returns (payment, line)."""
    wipe(PVA)
    wipe(PVB)
    sal = make(eid, mon, cur) if make else mpay(eid, mon, "Pay Aldous - test", "other", P1, 13, cur=cur)
    mpay(eid, mon, "Water for A - test", "utility", BILL, 13, cur=cur)
    if mon != M:
        c.post(BASE + "/api/months/open", headers=H, json={"entity_id": eid, "month": mon})
    j("post", "/api/budget/setup", json={"entity_id": eid, "month": mon})
    j("post", "/api/budget/header", json={"entity_id": eid, "month": mon, "balance": 100, "as_at": f"{mon}-10"})
    line = q("SELECT id FROM budget_lines WHERE payment_id = ?", (sal,))[0]["id"]
    write("the state older code left: the payment a salary, its line not", ("UPDATE payments SET category = 'salary' WHERE id = ?", (sal,)),
          ("UPDATE budget_lines SET category = 'other' WHERE id = ?", (line,)))
    return sal, line


def legacy_route(name, eid, cur, mon, go, make=None):
    """The legacy state, then the payment deleted by the route go(payment, company); what the line, the card and every other figure show."""
    sal, line = legacy_world(eid, mon, cur, make)
    want_card = BILL if cur == "MYR" else 0   # the card gives ringgit only
    state = (cat_of(line), q("SELECT category FROM payments WHERE id = ?", (sal,))[0]["category"])
    linked = seen(eid, mon)
    go(sal, eid)
    gone = not q("SELECT 1 FROM payments WHERE id = ?", (sal,))
    kept = q("SELECT category, payment_id, amount FROM budget_lines WHERE id = ?", (line,))
    card, sums, found = seen(eid, mon)
    # A route that deletes the bill's payment too (Tidy up takes the whole month) leaves its line counting nothing (payment removed).
    bill_left = q("SELECT 1 FROM payments WHERE entity_id = ? AND month = ? AND description = 'Water for A - test'", (eid, mon))
    want_after = want_card if bill_left else 0
    check(f"a line of type 'other' under a payment that is a salary now, the payment deleted by {name}: the line becomes a salary's, so the card is the "
          f"bill alone and no figure shown is the pay (the card less Due and overdue was the salary)",
          state == ("other", "salary") and linked[0] == want_card and not linked[2] and gone
          and kept == [{"category": "salary", "payment_id": None, "amount": P1}] and card == want_after and P1 not in sums.values() and not found,
          (state, linked, gone, kept, card, sums, found))


def tidy(sal, eid):
    j("post", f"/api/entities/{eid}/first-month", json={"month": M})
    j("post", "/api/months/tidy", json={"entity_id": eid, "reason": "test: the months before the first month tracked"})
    write("no first month again", ("UPDATE entities SET first_month = NULL WHERE id = ?", (eid,)))


def made_from_bank_line(eid, mon, cur):
    """A payment made by 'Create payment and link' from a bank line of the pay's amount (on a statement with other lines beside it)."""
    statement(eid)
    sid = q("SELECT s.id FROM statements s JOIN accounts a ON a.id = s.account_id WHERE a.entity_id = ?", (eid,))[0]["id"]
    ctx["line"] = write("a line to explain", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status) "
                                              "VALUES (?, 9, ?, 'TRANSFER TEST', ?, 1, NULL, 'unmatched')", (sid, day(13), -P1)))[0]
    j("post", f"/api/statement-lines/{ctx['line']}", json={"create_payment": {"description": "Pay Aldous - test", "category": "other"}})
    return q("SELECT payment_id FROM statement_lines WHERE id = ?", (ctx["line"],))[0]["payment_id"]


def made_from_voucher(eid, mon, cur):
    """A payment made by 'Create payment' from an SQL voucher of the pay's amount."""
    imp = write("an import", ("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'test.xlsx', ?, 1, 0)", (eid, db.now())))[0]
    ctx["entry"] = write("a voucher", ("INSERT INTO sql_entries (import_id, entity_id, doc_no, doc_date, description, payee, amount, direction, doc_type, kind, "
                                       "status) VALUES (?, ?, 'PV-R5-1', ?, 'Pay Aldous - test', 'Test payee', ?, 'out', 'PV', 'payment', 'unlinked')",
                                       (imp, eid, day(13), P1)))[0]
    j("post", f"/api/sql/entries/{ctx['entry']}", json={"create_payment": {"category": "other"}})
    return q("SELECT payment_id FROM sql_entries WHERE id = ?", (ctx["entry"],))[0]["payment_id"]


def recurring_pay(eid, mon, cur):
    """A recurring payment whose payment for the month nobody has touched (typed a salary: what the payee plans)."""
    ctx["payee"] = j("post", "/api/payees", json={"entity_id": eid, "name": "Aldous recurring r5 - test", "category": "salary", "amount": P1, "due_day": 28,
                                                  "month_offset": 1, "account_id": ACCT[(CODE[eid], "MYR")]})["id"]
    return q("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (ctx["payee"], mon))[0]["id"]


for eid, cur in ((PVA, "MYR"), (PVB, "MYR"), (PVA, "USD")):
    where = f"{'second company' if eid == PVB else 'first company'}{', pay in dollars' if cur == 'USD' else ''}"
    legacy_route(f"Remove ({where})", eid, cur, M, lambda sal, eid: j("delete", f"/api/payments/{sal}"))
    legacy_route(f"Tidy up the months before the first month tracked ({where})", eid, cur, PRIOR, tidy)
    if cur == "MYR":
        legacy_route(f"undoing the last bank line of a payment made from it ({where})", eid, cur, M,
                     lambda sal, eid: j("post", f"/api/statement-lines/{ctx['line']}", json={"payment_id": None}), make=made_from_bank_line)
        legacy_route(f"unlinking the SQL voucher a payment was made from ({where})", eid, cur, M,
                     lambda sal, eid: j("post", f"/api/sql/entries/{ctx['entry']}/unlink", json={}), make=made_from_voucher)
        legacy_route(f"stopping the recurring payment it came from ({where})", eid, cur, M,
                     lambda sal, eid: j("post", f"/api/payees/{ctx['payee']}/stop", json={"reason": "test: stopped"}), make=recurring_pay)

# A deletion that fails leaves no half change: the line's new type goes back with the rest (a document still on the payment stops the delete, as it would
# on a route that did not clear it first), nothing committed.
sal, line = legacy_world(PVA, M)
write("a document on the payment", ("INSERT INTO documents (payment_id, entity_id, month, doc_type, original_name, stored_path, sha256, size, uploaded_at) "
                                            "VALUES (?, ?, ?, 'invoice', 'test.pdf', 'x', 'x', 1, ?)", (sal, PVA, M, db.now())))
con = db.connect()
con.arm("user", "test: a deletion that fails")
try:
    budget.delete_payments(con, [sal])
    failed = None
except sqlite3.IntegrityError as ex:
    failed = str(ex)
con.rollback()
con.disarm()
con.close()
check("a deletion that fails leaves no half change: the payment stays and its line keeps the type it had",
      failed is not None and q("SELECT category FROM payments WHERE id = ?", (sal,)) == [{"category": "salary"}] and cat_of(line) == "other", (failed, cat_of(line)))
write("the document taken off again", ("DELETE FROM documents WHERE payment_id = ?", (sal,)))

# Nothing deletes from payments but budget.delete_payments, so a route added later can't forget the line.
hrp_dir = Path(budget.__file__).parent
raw = {f.name: len(re.findall(r"""execute(?:many)?\(\s*f?["']DELETE\s+FROM\s+payments\b""", f.read_text(encoding="utf-8"), re.I)) for f in hrp_dir.glob("*.py")}
check("no code in hrp/ deletes from payments but budget.delete_payments", {k: v for k, v in raw.items() if v} == {"budget.py": 1}, {k: v for k, v in raw.items() if v})

# A typed line linked to a pay payment (it takes the payment's type), then the payment removed.
wipe(PVA)
wipe(PVB)
sal = pay(PVA, "Pay Aldous - test", "salary", P1, 13)
pay(PVA, "Water for A - test", "utility", BILL, 13)
j("post", "/api/budget/setup", json={"entity_id": PVA, "month": M})
j("post", "/api/budget/header", json={"entity_id": PVA, "month": M, "balance": 100, "as_at": AT})
statement(PVA)
on = {r["payment_id"]: r["id"] for r in q("SELECT id, payment_id FROM budget_lines WHERE entity_id = ?", (PVA,))}
j("post", "/api/budget/lines/delete", json={"ids": [on[sal]]})
typed = j("post", "/api/budget/lines", json={"entity_id": PVA, "month": M, "description": "Pay by hand", "amount": P1, "currency": "MYR"})["result"]
j("patch", f"/api/budget/lines/{typed}", json={"payment_id": sal})
j("delete", f"/api/payments/{sal}")
card, sums, found = seen(PVA, M)
check("a line typed by hand, linked to a salary payment (it takes the salary type), then that payment removed: the line is a salary's and the card is the bill alone",
      cat_of(typed) == "salary" and card == BILL and not found, (cat_of(typed), card, sums, found))

# A line made while its payment was 'other', whose payment is gone, linked later to a salary payment with its words: by the app's own link
# (budget.link_new) and by Link to line / the Payment box (PATCH). It takes the salary's type, so the pay is out of the card, Due and overdue and
# Next up while linked and once that payment goes too (an earlier round kept the type that is not pay, and the card less Due and overdue was the salary).
for how in ("app", "box"):
    wipe(PVA)
    pay(PVA, "Water for A - test", "utility", BILL, 13)
    other = pay(PVA, "Pay Aldous - test", "other", P1, 13)
    j("post", "/api/budget/setup", json={"entity_id": PVA, "month": M})
    j("post", "/api/budget/header", json={"entity_id": PVA, "month": M, "balance": 100, "as_at": AT})
    statement(PVA)
    typed = next(r["id"] for r in q("SELECT id, payment_id FROM budget_lines WHERE entity_id = ?", (PVA,)) if r["payment_id"] == other)
    j("delete", f"/api/payments/{other}")
    sal = pay(PVA, "Pay Aldous - test", "salary", P1, 13)
    if how == "app":
        con = db.connect()
        con.arm("user", "test: the app links the month's lines to payments added since")
        budget.link_new(con, PVA, M)
        con.commit()
        con.disarm()
        con.close()
    else:
        j("patch", f"/api/budget/lines/{typed}", json={"payment_id": sal})
    linked = (q("SELECT category, payment_id FROM budget_lines WHERE id = ?", (typed,))[0], seen(PVA, M))
    j("delete", f"/api/payments/{sal}")
    card, sums, found = seen(PVA, M)
    check(f"a line of type 'other' linked to a salary payment ({'the app link' if how == 'app' else 'Link to line'}): it takes the salary type, the card is the bill "
          f"alone while linked and once that payment is removed, and no figure shown is the pay",
          linked[0] == {"category": "salary", "payment_id": sal} and linked[1][0] == BILL and not linked[1][2]
          and cat_of(typed) == "salary" and card == BILL and sums == {"MYR": BILL} and not found, (linked, cat_of(typed), card, sums, found))

# A bill's line moved onto a pay payment by mistake and moved back: the line is pay for good (a documented limit that fails towards
# privacy): the bill is left out of the card, Due and overdue and Next up until its line is deleted and added again; a person's pay is never shown.
wipe(PVA)
sal = pay(PVA, "Pay Aldous - test", "salary", P1, 13)
bill = pay(PVA, "Water for A - test", "utility", BILL, 13)
j("post", "/api/budget/setup", json={"entity_id": PVA, "month": M})
j("post", "/api/budget/header", json={"entity_id": PVA, "month": M, "balance": 100, "as_at": AT})
statement(PVA)
on = {r["payment_id"]: r["id"] for r in q("SELECT id, payment_id FROM budget_lines WHERE entity_id = ?", (PVA,))}
j("post", "/api/budget/lines/delete", json={"ids": [on[sal]]})
j("patch", f"/api/budget/lines/{on[bill]}", json={"payment_id": sal})
onto = (cat_of(on[bill]), seen(PVA, M)[0])
j("patch", f"/api/budget/lines/{on[bill]}", json={"payment_id": bill})   # (while it is on the salary's, the bill's own payment has no line and counts as itself)
card, sums, found = seen(PVA, M)
check("known limit: a bill's line moved onto a salary's payment by mistake and moved back is a salary's line for good: the bill is left out of the card and "
      "Due and overdue (hidden, never shown as pay) until the line is deleted and added again",
      onto == ("salary", BILL) and cat_of(on[bill]) == "salary" and card == 0 and sums == {} and not found, (onto, cat_of(on[bill]), card, sums, found))
j("post", "/api/budget/lines/delete", json={"ids": [on[bill]]})
j("post", "/api/budget/lines", json={"entity_id": PVA, "month": M, "payment_id": bill})
card, sums, found = seen(PVA, M)
check("...deleted and added again from the bill's payment, the bill counts again", card == BILL and sums == {"MYR": BILL} and not found, (card, sums, found))

# ---------- the same rule with the card as it was (the check finds what it is for) ----------
left, full = build("unlined", "unpaid", "unlined")
forbidden = subset_sums(full + [PB]) | subset_sums(left + [PB])
with db.connect() as con:
    figs = figures(con, DAYS[0], PVA)
    old_total = budget.view(con, PVA, M, AT)["totals"]["MYR"]
check("the check finds the card as it was: the total with pay, less the bills Due and overdue shows, is the salary",
      not leaks(figs, forbidden) and leaks({**figs, "the earlier card's still to pay": old_total}, forbidden), (figs, old_total))
build("unlined", "unpaid", "lined")
with db.connect() as con:
    figs = figures(con, DAYS[0], PVA)
    old_total = budget.view(con, PVA, M, AT)["totals"]["MYR"]
check("...and for the funds to request it showed (the total less the balance)",
      not leaks(figs, forbidden) and leaks({**figs, "the earlier card's funds to request": round(old_total - 100, 2), "the earlier card's balance": 100.0}, forbidden),
      (figs, old_total))
# Older than this change and left as it is: a statement whose only payment out is a salary shows that pay as the Bank card's money out.
wipe(PVA)
sal = pay(PVA, "Pay Aldous - test", "salary", P1, 13, paid=9)
sid = write("a statement of the salary alone", ("INSERT INTO statements (account_id, month, statement_date, opening, closing, imported_at, check_ok) "
                                               "VALUES (?, ?, ?, 20000.5, ?, ?, 1)", (ACCT[("PVA", "MYR")], M, day(28), round(20000.5 - P1, 2), db.now())))[0]
write("its line", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status) "
                   "VALUES (?, 1, ?, 'TRANSFER TEST', ?, ?, ?, 'matched')", (sid, day(9), -P1, round(20000.5 - P1, 2), sal)))
with db.connect() as con:
    out = ov.card(con, "bank", M, PVA, DAYS[0])["companies"][0]["totals"]["MYR"]["out"]
check("known limit, older than this change: the Bank card's money out for a statement whose only payment out is one salary is that pay",
      out == P1, out)

# The recurring payment's type changed to a salary (db.sync_payee retypes the month's payment nobody touched): its line is a salary's too, so the
# pay is out of the card when that payment goes.
wipe(PVA)
wipe(PVB)
rec = {"entity_id": PVA, "name": "Aldous recurring - test", "category": "other", "amount": P1, "due_day": 28, "month_offset": 1,
       "account_id": ACCT[("PVA", "MYR")]}
rid = j("post", "/api/payees", json=rec)["id"]
rsal = q("SELECT id, category FROM payments WHERE payee_id = ? AND month = ?", (rid, M))
pay(PVA, "Water for A - test", "utility", BILL, 13)
j("post", "/api/budget/setup", json={"entity_id": PVA, "month": M})
j("post", "/api/budget/header", json={"entity_id": PVA, "month": M, "balance": 100, "as_at": AT})
statement(PVA)
j("post", "/api/payees", json={**rec, "id": rid, "category": "salary"})
rsal2 = q("SELECT id, category FROM payments WHERE payee_id = ? AND month = ?", (rid, M))
rline = q("SELECT id, category FROM budget_lines WHERE payment_id = ?", (rsal2[0]["id"],)) if rsal2 else []
j("delete", f"/api/payments/{rsal2[0]['id']}")
card, sums, found = seen(PVA, M)
check("a recurring payment retyped from 'other' to a salary reaches its month's payment and that payment's line: removed, the card is the bill alone",
      rsal and rsal2 and rsal2[0]["category"] == "salary" and rline and rline[0]["category"] == "salary" and card == BILL and not found,
      (rsal, rsal2, rline, card, sums, found))

shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\noverview_pay_privacy_test: all passed")
