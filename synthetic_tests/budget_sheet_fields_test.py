"""What the budget's approval sheet needs kept (update 42), on made-up records only: gross and allowance/insurances on
recurring payments and budget lines, a line's own budget section, a payment type's part of the budget, and how they carry
over. It builds records at update 41 first (two made-up companies, a stored budget, a payment type the company added),
then runs the updates after it, and checks:
  - the update leaves every record as it was, the new boxes empty, and gives each money-out payment type its part of the
    budget (salary, director allowance, consultant fees and both claim types at the top; every other, an added one too, at
    the bottom);
  - Setup's payment type form has the part of the budget (money out only), a new type going at the bottom;
  - a recurring payment keeps gross and allowance (0 or more, empty = none; money in has none);
  - a line made from a payment takes its recurring payment's; next month's copy takes them from the line's recurring
    payment when it has either, else from the line before, with the line's own section; a line linked later takes them
    when it has neither; saving them on a recurring payment fills the lines that have neither in the current payroll
    month's budget and later ones only, never over a figure, never a filed month, and never again after a person cleared
    them unless they change;
  - they never change a total, a balance, the funds to request or a status;
  - each budget keeps a buffer percentage (0 to 100) and a typed fund requisition (never rounded or changed), and the
    server works out the suggested requisition: still to pay in ringgit less the balance plus the buffer's share of what
    is still to pay, at least 0, to the cent (half a cent up, as Excel rounds), none without a balance for that date;
  - the audit trail keeps every new column, with plain labels and the sections in words;
  - the setup file carries them (and a file without them leaves them empty and the payment types' parts as they are), and
    the recurring payments' Excel has the two columns.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_sheet_fields_test
"""
import copy
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

CHILD = len(sys.argv) > 2 and sys.argv[1] == "--import"
tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-fields-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from openpyxl import load_workbook  # noqa: E402

from hrp import auditread, budget, config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:700])


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


def write(why, *statements):
    """Changes made straight to the records, in the audit trail as a person's."""
    con = db.connect()
    con.arm("user", "test: " + why)
    for sql, args in statements:
        con.execute(sql, args)
    con.commit()
    con.disarm()
    con.close()


c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(method, path, **kw):
    return getattr(c, method)(BASE + path, headers=H, **kw)


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:500])
    return r.get_json()


def error(method, path, status=400, **kw):
    """The message of a refusal, or what was answered instead."""
    r = call(method, path, **kw)
    body = r.get_json(silent=True) or {}
    return body.get("error", "") if r.status_code == status else f"answered {r.status_code}: {body}"


if CHILD:  # a new install of its own: imports a setup file, then says what it holds
    db.init()
    data = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    r = call("post", "/api/setup/import", json={"setup": data, "reason": "test: import"})
    held = {"status": r.status_code, "answer": r.get_json(),
            "types": q("SELECT * FROM payment_types ORDER BY key"), "payees": q("SELECT * FROM payees ORDER BY name")}
    Path(sys.argv[3]).write_text(json.dumps(held), encoding="utf-8")
    raise SystemExit(0)

# ---------- records at update 41, as the app had them before ----------
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QXS", "name": "Quillhaven Synthetic Sdn Bhd", "accounts": [
        {"label": "Current one", "bank": "Sample Bank", "number": "000-901"},
        {"label": "Dollar one", "bank": "Sample Bank", "number": "000-902", "currency": "USD"}]},
    {"code": "QXT", "name": "Quillhaven Trial Sdn Bhd", "accounts": [{"label": "Current two", "bank": "Sample Bank", "number": "000-903"}]},
]}), encoding="utf-8")
full = db.MIGRATIONS[:]
db.MIGRATIONS[:] = full[:41]
db.init()
check("the records start at update 41, without the new columns", q("PRAGMA user_version")[0]["user_version"] == 41
      and "gross" not in {x["name"] for x in q("PRAGMA table_info(payees)")})
meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
QXS, QXT = IDS["QXS"], IDS["QXT"]
ACCT = {(e["code"], a["currency"]): a["id"] for e in meta["entities"] for a in e["accounts"]}
M = db.current_cycle()
BEFORE, NEXT, LATER = db.shift_month(M, -1), db.shift_month(M, 1), db.shift_month(M, 2)
old_type = j("post", "/api/setup/payment_types", json={"fields": {"key": "water_bill", "label": "Water bill (test)", "direction": "out"}})
old_in = j("post", "/api/setup/payment_types", json={"fields": {"key": "deposit_in", "label": "Deposit received (test)", "direction": "in"}})


def payee(eid, name, cat, amount, **more):
    return j("post", "/api/payees", json={"entity_id": eid, "name": name, "desc_template": name + " - {M}", "category": cat,
                                          "amount": amount, "due_day": 10, "month_offset": 0,
                                          "account_id": ACCT[("QXS" if eid == QXS else "QXT", "MYR")], **more})


P_SAL = payee(QXS, "Pay Alpha - test", "salary", 4000)["id"]
P_CON = payee(QXS, "Advice Beta - test", "consultant", 900)["id"]
P_UTL = payee(QXS, "Power Gamma - test", "utility", 150)["id"]
for m in (BEFORE, M):
    j("post", "/api/months/open", json={"entity_id": QXS, "month": m})
# gross sent to records below update 42 is left alone (nowhere to keep it)
r = call("post", "/api/payees", json={"id": P_SAL, "entity_id": QXS, "name": "Pay Alpha - test", "category": "salary", "gross": 5})
check("below update 42 a save with gross still works, as before", r.status_code == 200, r.data[:300])
j("post", "/api/budget/setup", json={"entity_id": QXS, "month": BEFORE})
j("post", "/api/budget/header", json={"entity_id": QXS, "month": BEFORE, "balance": 700, "as_at": f"{BEFORE}-05"})
before_lines = q("SELECT * FROM budget_lines ORDER BY id")
before_payees = q("SELECT * FROM payees ORDER BY id")
before_budgets = q("SELECT * FROM budgets ORDER BY entity_id, month")

db.MIGRATIONS[:] = full
db.init()
check("every update has run", q("PRAGMA user_version")[0]["user_version"] == len(full) >= 42)


def same_but_new(before, after, new):
    return len(before) == len(after) and all({k: v for k, v in a.items() if k not in new} == b and all(a[k] is None for k in new)
                                             for b, a in zip(before, after))


check("update 42 leaves the recurring payments as they were, with gross and allowance empty",
      same_but_new(before_payees, q("SELECT * FROM payees ORDER BY id"), ("gross", "allowance", "zakat")))  # 52 runs after it: its zakat mark empty too
check("...the budget lines too, with gross, allowance and section empty",
      same_but_new(before_lines, q("SELECT * FROM budget_lines ORDER BY id"), ("gross", "allowance", "section", "payment_removed", "linked_auto", "linked_auto_was")))  # 43 runs after it: its three marks empty too
check("...and the budgets, with no buffer and no fund requisition",
      same_but_new(before_budgets, q("SELECT * FROM budgets ORDER BY entity_id, month"), ("buffer_pct", "requisition")))
parts = {t["key"]: t["budget_section"] for t in q("SELECT key, budget_section FROM payment_types")}
check("...the salary, director allowance, consultant fee and both claim types go in the top part",
      {k for k, v in parts.items() if v == "top"} == {"salary", "director", "consultant", "claim", "claim_overseas"}, parts)
check("...statutory, utility, rental, transfer, other and the type the company added go at the bottom",
      {k for k, v in parts.items() if v == "bottom"} == {"statutory", "utility", "rental", "transfer", "other", "water_bill"}, parts)
check("...and money in has no part of the budget", parts["receipt"] is None and parts["deposit_in"] is None, parts)

# ---------- Setup's payment type form ----------
kinds = j("get", "/api/setup/types")["kinds"]["payment_types"]
field = next((f for f in kinds["fields"] if f["key"] == "budget_section"), None)
check("Setup's payment type form offers the part of the budget in plain words",
      field and field.get("options") == [["top", "Salary and claim payments"], ["bottom", "Statutory and utility payments"]]
      and "budget" in field.get("hint", ""), field)
check("...in a group of its own on the form", ["Budget", ["budget_section"]] in [list(g) for g in kinds["field_groups"]], kinds["field_groups"])
types_now = lambda: {x["key"]: x for x in j("get", "/api/setup/payment_types")["rows"]}
j("post", "/api/setup/payment_types", json={"fields": {"key": "site_cost", "label": "Site cost (test)", "direction": "out"}})
check("a type the company adds goes at the bottom until changed", types_now()["site_cost"].get("budget_section") == "bottom", types_now()["site_cost"])
j("patch", f"/api/setup/payment_types/{types_now()['site_cost']['id']}", json={"fields": {"budget_section": "top"}})
check("...and can be moved to the top", types_now()["site_cost"].get("budget_section") == "top")
j("patch", f"/api/setup/payment_types/{types_now()['site_cost']['id']}", json={"fields": {"budget_section": ""}})
check("...emptied, it is the bottom part again", types_now()["site_cost"].get("budget_section") == "bottom")
j("post", "/api/setup/payment_types", json={"fields": {"key": "grant_in", "label": "Grant received (test)", "direction": "in"}})
check("a money-in type is added with no part of the budget", types_now()["grant_in"].get("budget_section") is None, types_now()["grant_in"])
e = error("patch", f"/api/setup/payment_types/{types_now()['grant_in']['id']}", json={"fields": {"budget_section": "top"}})
check("...and giving it one is refused: only money out goes on the budget", "money out" in e, e)
e = error("patch", f"/api/setup/payment_types/{types_now()['rental']['id']}", json={"fields": {"budget_section": "middle"}})
check("a part of the budget that doesn't exist is refused", "Part of the budget" in e, e)

# ---------- recurring payments keep gross and allowance ----------


def save_payee(pid, **fields):
    row = q("SELECT * FROM payees WHERE id = ?", (pid,))[0]
    return call("post", "/api/payees", json={"id": pid, "entity_id": row["entity_id"], "name": row["name"], "category": row["category"], **fields})


def kept(pid):
    r = q("SELECT * FROM payees WHERE id = ?", (pid,))[0]
    return (r.get("gross"), r.get("allowance"))


r = save_payee(P_UTL, gross=-1)
check("a gross below 0 is refused with a plain message", r.status_code == 400 and "Gross: give an amount of 0 or more" in r.get_json()["error"], r.data[:300])
r = save_payee(P_UTL, allowance="ten")
check("...and an allowance that isn't a number", r.status_code == 400 and r.get_json()["error"].startswith("Allowance / Insurances:"), r.data[:300])
r = save_payee(P_UTL, gross=True)
check("...and yes or no is not an amount", r.status_code == 400, r.data[:300])
r = save_payee(P_UTL, gross=10.456, allowance=0)
check("gross and allowance are kept to the cent, 0 included", r.status_code == 200 and kept(P_UTL) == (10.46, 0.0), (r.data[:200], kept(P_UTL)))
r = save_payee(P_UTL, notes="A test note")
check("a save that doesn't send them keeps them", r.status_code == 200 and kept(P_UTL) == (10.46, 0.0), kept(P_UTL))
save_payee(P_UTL, gross=None, allowance="")
check("...and empty is none", kept(P_UTL) == (None, None), kept(P_UTL))
# too large to be an amount: a whole number of 400 figures can't even be held as a decimal one
TOO_BIG = (10 ** 400, 1e308, 1e12 + 1)
got = [(field, save_payee(P_UTL, **{field: v})) for field in ("gross", "allowance") for v in TOO_BIG]
check("a figure too large to be an amount is refused with the plain message, never a server error, and nothing kept",
      [(r.status_code, (r.get_json(silent=True) or {}).get("error", "").split(":")[0]) for _, r in got]
      == [(400, "Gross")] * 3 + [(400, "Allowance / Insurances")] * 3 and kept(P_UTL) == (None, None),
      ([r.status_code for _, r in got], kept(P_UTL)))
r = call("post", "/api/payees", json={"entity_id": QXS, "name": "Too large - test", "category": "utility", "gross": 10 ** 400})
check("...for a new recurring payment too, which isn't added", r.status_code == 400 and not q("SELECT 1 FROM payees WHERE name = 'Too large - test'"), r.data[:300])
r = save_payee(P_UTL, gross=1e12)
check("...the largest taken is a million million, as for a typed fund requisition", r.status_code == 200 and kept(P_UTL) == (1e12, None), (r.data[:200], kept(P_UTL)))
save_payee(P_UTL, gross=None)
P_IN = payee(QXS, "Rent in Delta - test", "receipt", 300, direction="in", gross=500, allowance=20)["id"]
check("money in has no gross or allowance: neither is kept", kept(P_IN) == (None, None), kept(P_IN))
listed = {p["id"]: p for p in j("get", f"/api/payees?entity={QXS}&month={M}")}
check("the recurring payments' list gives them", "gross" in listed[P_SAL] and "allowance" in listed[P_SAL], listed[P_SAL])

# ---------- carrying over ----------
view = lambda m, eid=QXS: j("get", f"/api/budget?entity={eid}&month={m}")


def line_of(m, payee_id, eid=QXS):
    rows = q("SELECT * FROM budget_lines WHERE entity_id = ? AND month = ? AND payee_id = ? ORDER BY id", (eid, m, payee_id))
    return rows[0] if rows else {}


def figs(row):
    return (row.get("gross"), row.get("allowance"))


def budget_sheet(eid, m=None):
    with db.connect() as con:
        return budget.sheet(con, eid, m or M)


# a recurring payment's figures saved before the month before's lines have any: only the current month on is filled
save_payee(P_SAL, gross=4600, allowance=310)
check("saving gross and allowance on a recurring payment leaves an earlier month's budget alone",
      figs(line_of(BEFORE, P_SAL)) == (None, None), line_of(BEFORE, P_SAL))
write("figures kept on the earlier month's consultant and utility lines",
      ("UPDATE budget_lines SET gross = 77, allowance = 7 WHERE month = ? AND payee_id IN (?, ?)", (BEFORE, P_CON, P_UTL)))
write("an earlier month's utility line with a section of its own", ("UPDATE budget_lines SET section = 'top' WHERE month = ? AND payee_id = ?", (BEFORE, P_UTL)))
write("a buffer and a typed requisition on the earlier month", ("UPDATE budgets SET buffer_pct = 5, requisition = 12000 WHERE month = ?", (BEFORE,)))
j("post", "/api/budget/setup", json={"entity_id": QXS, "month": M})
check("next month's copy takes the figures of the line's recurring payment when it has either",
      figs(line_of(M, P_SAL)) == (4600, 310), line_of(M, P_SAL))
check("...else the line before's", figs(line_of(M, P_CON)) == (77, 7) and figs(line_of(M, P_UTL)) == (77, 7), (line_of(M, P_CON), line_of(M, P_UTL)))
check("...and the line's own section", line_of(M, P_UTL).get("section") == "top" and line_of(M, P_SAL).get("section") is None, line_of(M, P_UTL))
hdr = q("SELECT * FROM budgets WHERE entity_id = ? AND month = ?", (QXS, M))[0]
check("...the buffer percentage is copied, the fund requisition is not", (hdr.get("buffer_pct"), hdr.get("requisition")) == (5, None), hdr)

# a month budgeted from its payments (no month before): each line takes its recurring payment's
P_T = payee(QXT, "Pay Epsilon - test", "salary", 3000, gross=3500, allowance=125)["id"]
P_T2 = payee(QXT, "Lease Zeta - test", "rental", 800)["id"]
j("post", "/api/months/open", json={"entity_id": QXT, "month": M})
j("post", "/api/budget/setup", json={"entity_id": QXT, "month": M})
check("a budget made from the month's payments: each line takes its recurring payment's gross and allowance",
      figs(line_of(M, P_T, QXT)) == (3500, 125) and figs(line_of(M, P_T2, QXT)) == (None, None), (line_of(M, P_T, QXT), line_of(M, P_T2, QXT)))
pay_t = q("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (P_T, M))[0]["id"]
j("delete", f"/api/budget/lines/{line_of(M, P_T, QXT)['id']}")
lid = j("post", "/api/budget/lines", json={"entity_id": QXT, "month": M, "payment_id": pay_t})["result"]
check("...a line added from a payment takes them too", figs(q("SELECT * FROM budget_lines WHERE id = ?", (lid,))[0]) == (3500, 125))

# linked later: by hand and by itself (link_new)
patch = lambda lid, **f: call("patch", f"/api/budget/lines/{lid}", json=f)
one = lambda lid: q("SELECT * FROM budget_lines WHERE id = ?", (lid,))[0]
patch(lid, payment_id=None)
check("a line taken off its payment keeps its figures", figs(one(lid)) == (3500, 125) and one(lid)["payment_id"] is None, one(lid))
patch(lid, gross="", allowance=None)
check("a person can clear them on a line", figs(one(lid)) == (None, None), one(lid))
patch(lid, payment_id=pay_t)
check("a line linked by hand with neither takes its recurring payment's", figs(one(lid)) == (3500, 125), one(lid))
patch(lid, gross=None, allowance=None)
patch(lid, payment_id=pay_t)
check("...linking it to the payment it is on already fills nothing again", figs(one(lid)) == (None, None), one(lid))
patch(lid, payment_id=None)
patch(lid, allowance=9)
patch(lid, payment_id=pay_t)
check("...a line with either figure of its own keeps its own", figs(one(lid)) == (None, 9), one(lid))
patch(lid, payment_id=None)
patch(lid, allowance=None)
patch(lid, payment_id=pay_t, gross=1)
check("...what the same change types wins over the recurring payment's", figs(one(lid)) == (1, None), one(lid))
r = patch(lid, gross="2,5")
check("a line's gross that isn't a number is refused with a plain message", r.status_code == 400 and r.get_json()["error"].startswith("Gross:"), r.data[:300])
r = patch(lid, allowance=-0.01)
check("...and an allowance below 0", r.status_code == 400 and r.get_json()["error"].startswith("Allowance / Insurances:"), r.data[:300])
r = patch(lid, gross=12.345, section="top")
check("a person can change them on a line, kept to the cent, and choose its section",
      r.status_code == 200 and one(lid).get("gross") == 12.35 and one(lid).get("section") == "top", (r.data[:200], one(lid)))
patch(lid, section="")
check("...and set it back to follow the payment type", one(lid).get("section") is None, one(lid))
r = patch(lid, section="middle")
check("a section that doesn't exist is refused with a plain message", r.status_code == 400 and r.get_json()["error"].startswith("Section:"), r.data[:300])
before_big = figs(one(lid))
got = [patch(lid, **{field: v}) for field in ("gross", "allowance") for v in (10 ** 400, "1" + "0" * 400, 1e308, 1e12 + 1)]
check("a line's gross or allowance too large to be an amount is refused the same way, the line left as it was",
      [(r.status_code, (r.get_json(silent=True) or {}).get("error", "").split(":")[0]) for r in got]
      == [(400, "Gross")] * 4 + [(400, "Allowance / Insurances")] * 4 and figs(one(lid)) == before_big, ([r.status_code for r in got], figs(one(lid))))
r = patch(lid, allowance=1e12)
check("...and a million million is taken", r.status_code == 200 and one(lid).get("allowance") == 1e12, r.data[:300])
patch(lid, allowance=before_big[1])

# a link put right: what the app carried from the first recurring payment never stays on a line of another's
R_A = payee(QXT, "Pay Quorra - test", "salary", 3500, gross=3600, allowance=100)["id"]
R_B = payee(QXT, "Pay Brannoc - test", "salary", 3000, gross=9900, allowance=700)["id"]
R_NONE = payee(QXT, "Pay Iseult - test", "salary", 2000)["id"]


def loose_payment(desc, payee_id, month=M):
    """A salary payment of the month, of a recurring payment or (payee_id None) a one-off."""
    pid = j("post", "/api/payments", json={"entity_id": QXT, "month": month, "description": desc, "category": "salary", "amount": 100,
                                           "account_id": ACCT[("QXT", "MYR")], "due_date": f"{month}-22"})["id"]
    if payee_id:
        write("the payment is of a recurring payment", ("UPDATE payments SET payee_id = ? WHERE id = ?", (payee_id, pid)))
    return pid


pay_a, pay_b, pay_b2 = loose_payment("Quorra pay - test", R_A), loose_payment("Brannoc pay - test", R_B), loose_payment("Brannoc other - test", R_B)
pay_none, pay_off = loose_payment("Iseult pay - test", R_NONE), loose_payment("One off - test", None)
rl = j("post", "/api/budget/lines", json={"entity_id": QXT, "month": M, "description": "Quorra salary - test", "amount": 3500, "currency": "MYR"})["result"]


def wrongly_linked():
    """The line as one linked to Brannoc's payment by mistake: no payment, and nothing of anyone's kept, then linked."""
    patch(rl, payment_id=None)
    write("the line as typed", ("UPDATE budget_lines SET gross = NULL, allowance = NULL, payee_id = NULL WHERE id = ?", (rl,)))
    patch(rl, payment_id=pay_b)
    return figs(one(rl))


first = wrongly_linked()
patch(rl, payment_id=pay_a)
check("a line linked to the wrong payment, then straight to the right one, takes the right recurring payment's gross and allowance",
      first == (9900, 700) and figs(one(rl)) == (3600, 100), (first, one(rl)))
wrongly_linked()
patch(rl, payment_id=None)
between = figs(one(rl))
patch(rl, payment_id=pay_a)
check("...the same by way of Not linked, the line keeping its figures while it is on no payment",
      between == (9900, 700) and figs(one(rl)) == (3600, 100), (between, one(rl)))
wrongly_linked()
patch(rl, payment_id=pay_none)
check("...linked on to a payment of a recurring payment that has none, the other's figures are taken off it",
      figs(one(rl)) == (None, None), one(rl))
patch(rl, payment_id=pay_a)
check("...and the right one linked after that is taken", figs(one(rl)) == (3600, 100), one(rl))
# a payment added by hand is of no recurring payment: it says of no one that the line's figures are another's
pay_off2 = loose_payment("One off again - test", None)
wrongly_linked()
patch(rl, payment_id=pay_off)
on_one = (figs(one(rl)), one(rl)["payee_id"])
patch(rl, payment_id=pay_off2)
on_two = (figs(one(rl)), one(rl)["payee_id"])
patch(rl, payment_id=None)
patch(rl, payment_id=pay_a)
check("...linked on to payments added by hand the figures stay, the line still counting as their recurring payment's",
      on_one == ((9900, 700), R_B) and on_two == ((9900, 700), R_B), (on_one, on_two))
check("...so the right one linked after that still takes its own", figs(one(rl)) == (3600, 100) and one(rl)["payee_id"] == R_A, one(rl))
# the reported path: the month's payment deleted and added again by hand, then Link to line or the Payment box
R_H = payee(QXT, "Pay Verrin - test", "salary", 4100, gross=5000, allowance=120)["id"]
for how, extra in (("Link to line", {"if_unlinked": True}), ("the Payment box", {})):
    was = loose_payment(f"Verrin pay by {how} - test", R_H)
    vl = j("post", "/api/budget/lines", json={"entity_id": QXT, "month": M, "payment_id": was})["result"]
    carried = figs(one(vl))
    j("delete", f"/api/payments/{was}")
    again = loose_payment(f"Verrin pay by {how} - test", None)
    patch(vl, payment_id=again, **extra)
    patch(vl, payment_id=again, **extra)  # asked again, as from a page that is behind
    check(f"a payment deleted, added again by hand and linked with {how}: the line keeps its gross and allowance",
          carried == (5000, 120) and one(vl)["payment_id"] == again and figs(one(vl)) == (5000, 120) and one(vl)["payee_id"] == R_H,
          (carried, one(vl)))
    sheet_row = next((r for r in budget_sheet(QXT)["sections"]["top"] if r["line_id"] == vl), {})
    check(f"...and the approval sheet's row has them ({how})", (sheet_row.get("gross"), sheet_row.get("allowance")) == (5000, 120), sheet_row)
    j("delete", f"/api/budget/lines/{vl}")
    j("delete", f"/api/payments/{again}")
wrongly_linked()
patch(rl, payment_id=pay_off)
write("Brannoc's recurring payment given other figures since", ("UPDATE payees SET gross = 9950 WHERE id = ?", (R_B,)))
patch(rl, payment_id=pay_off)
check("...the payment added by hand it is on, sent again, forgets nothing, also with the recurring payment's figures changed since",
      figs(one(rl)) == (9900, 700) and one(rl)["payee_id"] == R_B, one(rl))
write("Brannoc's figures put back", ("UPDATE payees SET gross = 9900 WHERE id = ?", (R_B,)))
# a line on a payment added by hand, its figures then cleared: saving the recurring payment's doesn't fill it again
wrongly_linked()
patch(rl, payment_id=pay_off)
patch(rl, gross=None, allowance=None)
save_payee(R_B, gross=9901)
check("...once cleared there, a save on that recurring payment doesn't fill a line on a payment added by hand",
      figs(one(rl)) == (None, None), one(rl))
write("Brannoc's figures put back", ("UPDATE payees SET gross = 9900 WHERE id = ?", (R_B,)))
# a line never of any recurring payment keeps what a person typed on it, and stays of none
wrongly_linked()
patch(rl, payment_id=None)
write("the line as one typed by hand", ("UPDATE budget_lines SET gross = 61, allowance = 6, payee_id = NULL WHERE id = ?", (rl,)))
patch(rl, payment_id=pay_off)
check("...and a typed line's own figures stay on a payment added by hand, the line of no recurring payment",
      figs(one(rl)) == (61, 6) and one(rl)["payee_id"] is None, one(rl))
wrongly_linked()
patch(rl, allowance=800)
patch(rl, payment_id=pay_a)
check("...once a person changed a figure on the line, both are theirs and stay", figs(one(rl)) == (9900, 800), one(rl))
wrongly_linked()
patch(rl, payment_id=pay_a, gross=5)
check("...a figure typed in the same change wins, and the other is the right recurring payment's", figs(one(rl)) == (5, 100), one(rl))
wrongly_linked()
write("Brannoc's recurring payment given other figures since", ("UPDATE payees SET gross = 9950 WHERE id = ?", (R_B,)))
patch(rl, payment_id=pay_b2)
check("...another payment of the same recurring payment leaves the line's figures as they are", figs(one(rl)) == (9900, 700), one(rl))
write("Brannoc's figures put back", ("UPDATE payees SET gross = 9900 WHERE id = ?", (R_B,)))
patch(rl, payment_id=None)
R_GONE = payee(QXT, "Pay Evander - test", "salary", 1000, gross=8800, allowance=600)["id"]  # no payment of its own to link to
write("the line carries a recurring payment's figures, and a payment added since matches it by its words, of one with none",
      ("UPDATE budget_lines SET gross = 8800, allowance = 600, payee_id = ?, description = 'Matched by words - test' WHERE id = ?", (R_GONE, rl)))
# Added under other words, then given the line's: a payment of a recurring payment is never added by hand, so the app's own link
# of a payment just added (budget.link_payment) is not what this checks; month opening's link (link_new) is.
pay_words = loose_payment("Not yet matching - test", R_NONE)
write("the payment's words now match the line", ("UPDATE payments SET description = 'Matched by words - test' WHERE id = ?", (pay_words,)))
def link_new(m):
    with db.connect() as con:
        con.arm("user", "test: link what was added since")
        budget.link_new(con, QXT, m)
        con.commit()
        con.disarm()


link_new(M)
check("...a link the app makes by itself takes them off too", one(rl)["payment_id"] == pay_words and figs(one(rl)) == (None, None), one(rl))
patch(rl, payment_id=None)
write("the line carries that recurring payment's figures again, and a payment added by hand matches it by its words",
      ("UPDATE budget_lines SET gross = 8800, allowance = 600, payee_id = ?, description = 'Matched by hand words - test' WHERE id = ?",
       (R_GONE, rl)))
pay_hand = loose_payment("Matched by hand words - test", None)
link_new(M)
check("...while one it makes to a payment added by hand leaves them on the line",
      one(rl)["payment_id"] == pay_hand and figs(one(rl)) == (8800, 600) and one(rl)["payee_id"] == R_GONE, one(rl))
# next month's copy: a line matched by its words to a payment of another recurring payment
QXU_M, QXU_NEXT = db.shift_month(M, 3), db.shift_month(M, 4)
write("a month's budget with a line of Brannoc's figures as carried, and one with figures a person typed",
      ("INSERT INTO budgets (entity_id, month, set_up_at) VALUES (?, ?, ?)", (QXT, QXU_M, db.now())),
      ("INSERT INTO budget_lines (entity_id, month, description, amount, currency, payee_id, category, sort, gross, allowance) "
       "VALUES (?, ?, 'Site role - test', 100, 'MYR', ?, 'salary', 0, 9900, 700)", (QXT, QXU_M, R_B)),
      ("INSERT INTO budget_lines (entity_id, month, description, amount, currency, payee_id, category, sort, gross, allowance) "
       "VALUES (?, ?, 'Desk role - test', 100, 'MYR', ?, 'salary', 1, 1234, 5)", (QXT, QXU_M, R_B)))
loose_payment("Site role - test", R_NONE, QXU_NEXT)
loose_payment("Desk role - test", R_NONE, QXU_NEXT)
j("post", "/api/budget/setup", json={"entity_id": QXT, "month": QXU_NEXT})
copied = {r["description"]: r for r in q("SELECT * FROM budget_lines WHERE entity_id = ? AND month = ?", (QXT, QXU_NEXT))}
check("next month's copy doesn't hand another recurring payment's carried figures to a line matched by its words",
      copied.get("Site role - test", {}).get("payee_id") == R_NONE and figs(copied["Site role - test"]) == (None, None), copied.get("Site role - test"))
check("...while figures a person typed are still copied from the line before", figs(copied.get("Desk role - test", {})) == (1234, 5),
      copied.get("Desk role - test"))
# ...and matched by its words to a payment added by hand: the line's own recurring payment's, else the line before's
HAND_M, HAND_NEXT = db.shift_month(M, 5), db.shift_month(M, 6)
R_BARE = payee(QXT, "Pay Oswin - test", "salary", 900)["id"]
write("a month's budget: a line of a recurring payment with figures (given others since) and one of a recurring payment with none",
      ("INSERT INTO budgets (entity_id, month, set_up_at) VALUES (?, ?, ?)", (QXT, HAND_M, db.now())),
      ("INSERT INTO budget_lines (entity_id, month, description, amount, currency, payee_id, category, sort, gross, allowance) "
       "VALUES (?, ?, 'Yard role - test', 100, 'MYR', ?, 'salary', 0, 4900, 110)", (QXT, HAND_M, R_H)),
      ("INSERT INTO budget_lines (entity_id, month, description, amount, currency, payee_id, category, sort, gross, allowance) "
       "VALUES (?, ?, 'Gate role - test', 100, 'MYR', ?, 'salary', 1, 77, 8)", (QXT, HAND_M, R_BARE)))
loose_payment("Yard role - test", None, HAND_NEXT)
loose_payment("Gate role - test", None, HAND_NEXT)
j("post", "/api/budget/setup", json={"entity_id": QXT, "month": HAND_NEXT})
copied = {r["description"]: r for r in q("SELECT * FROM budget_lines WHERE entity_id = ? AND month = ?", (QXT, HAND_NEXT))}
yard, gate = copied.get("Yard role - test", {}), copied.get("Gate role - test", {})
check("next month's copy of a line matched to a payment added by hand takes the line's recurring payment's figures",
      yard.get("payment_id") and figs(yard) == (5000, 120) and yard.get("payee_id") == R_H, yard)
check("...else the line before's, a line with nothing carried being of no recurring payment",
      gate.get("payment_id") and figs(gate) == (77, 8) and gate.get("payee_id") is None, gate)

# link_new: the recurring ones linked when the month is opened
j("post", "/api/months/open", json={"entity_id": QXT, "month": NEXT})
write("the next month's payments taken out, as if added after the budget was set up",
      ("DELETE FROM payments WHERE entity_id = ? AND month = ?", (QXT, NEXT)))
j("post", "/api/budget/setup", json={"entity_id": QXT, "month": NEXT})
nl = line_of(NEXT, P_T2, QXT)
write("the copied rental line without figures, the recurring payment given them straight in the records",
      ("UPDATE budget_lines SET gross = NULL, allowance = NULL WHERE id = ?", (nl.get("id"),)),
      ("UPDATE payees SET gross = 640, allowance = 4 WHERE id = ?", (P_T2,)))
j("post", f"/api/payees/{P_T2}/add-to-month", json={"month": NEXT})
nl = one(nl["id"]) if nl else {}
check("a line linked by the app to a payment added since takes its recurring payment's when it has neither",
      nl.get("payment_id") and figs(nl) == (640, 4), nl)

# saving on the recurring payment fills the current payroll month's budget and later ones only, never over a figure
j("post", "/api/budget/setup", json={"entity_id": QXS, "month": NEXT})
j("post", "/api/budget/setup", json={"entity_id": QXS, "month": LATER})
write("the consultant's lines of every month emptied, the later one with a figure of its own",
      ("UPDATE budget_lines SET gross = NULL, allowance = NULL WHERE payee_id = ?", (P_CON,)),
      ("UPDATE budget_lines SET gross = 1 WHERE payee_id = ? AND month = ?", (P_CON, LATER)))
r = save_payee(P_CON, gross=1000, allowance=50)
got = {m: figs(line_of(m, P_CON)) for m in (BEFORE, M, NEXT, LATER)}
check("saving them on a recurring payment fills its lines that have neither, in the current payroll month's budget and later",
      got[M] == (1000, 50) and got[NEXT] == (1000, 50), got)
check("...never an earlier month, and never over a line's own figure", got[BEFORE] == (None, None) and got[LATER] == (1, None), got)
check("...and the save says which budgets it filled",
      any(f"{db.month_label(M)} budget: gross and allowance filled in" in x for x in (r.get_json() or {}).get("changes", [])), r.get_json())
patch(line_of(M, P_CON)["id"], gross=None, allowance=None)
save_payee(P_CON, notes="Another test note", gross=1000, allowance=50)
check("...a line a person cleared stays cleared when the recurring payment is saved with the same figures",
      figs(line_of(M, P_CON)) == (None, None), line_of(M, P_CON))
save_payee(P_CON, gross=1100)
check("...and takes the new ones when they change", figs(line_of(M, P_CON)) == (1100, 50), line_of(M, P_CON))
patch(line_of(M, P_CON)["id"], gross=None, allowance=None)
j("post", "/api/months/close", json={"entity_id": QXS, "month": M, "closed": True})
refused = patch(line_of(M, P_CON)["id"], gross=5)
patch(line_of(NEXT, P_CON)["id"], gross=None, allowance=None)
save_payee(P_CON, gross=1200)
check("...a month marked as filed is left as it is, a later open one is filled",
      figs(line_of(M, P_CON)) == (None, None) and figs(line_of(NEXT, P_CON)) == (1200, 50), (line_of(M, P_CON), line_of(NEXT, P_CON)))
check("...and a filed month's line can't be changed by hand either", refused.status_code == 400, refused.status_code)
j("post", "/api/months/close", json={"entity_id": QXS, "month": M, "closed": False})

# ---------- information only ----------
DROPPED = ("gross", "allowance")


def figures_of(d):
    """The budget's answer without the information-only figures themselves."""
    if isinstance(d, dict):
        return {k: figures_of(v) for k, v in d.items() if k not in DROPPED}
    return [figures_of(v) for v in d] if isinstance(d, list) else d


j("post", "/api/budget/header", json={"entity_id": QXS, "month": M, "balance": 1000, "as_at": f"{M}-02"})
# every kind of row: lines on a payment, a typed line, and a payment of a recurring payment with no line
j("post", "/api/budget/lines", json={"entity_id": QXS, "month": M, "description": "Typed for the figures - test", "amount": 11})
j("delete", f"/api/budget/lines/{line_of(M, P_UTL)['id']}")
plain = view(M)
write("huge gross and allowance on every line and recurring payment",
      ("UPDATE budget_lines SET gross = 999999, allowance = 888888 WHERE entity_id = ?", (QXS,)),
      ("UPDATE payees SET gross = 777777, allowance = 666666 WHERE entity_id = ?", (QXS,)))
loud = view(M)
rows_now = loud["lines"] + loud.get("unlined", [])
check("gross and allowance change no total, balance, funds figure or status, on lines, typed lines and payments with no line",
      any(x.get("payment_id") is None for x in loud["lines"]) and any(x.get("payee_id") == P_UTL for x in loud.get("unlined", []))
      and all(x.get("gross") in (999999, 777777) for x in rows_now)
      and figures_of(loud) == figures_of(plain) and loud["funds_to_request"] == plain["funds_to_request"] > 0,
      [(x["description"], x.get("gross"), x.get("net")) for x in rows_now])

# ---------- the fund requisition and its buffer ----------
header = lambda **f: call("post", "/api/budget/header", json={"entity_id": QXT, "month": M, **f})
req = lambda as_at=None: j("get", f"/api/budget?entity={QXT}&month={M}" + (f"&as_at={as_at}" if as_at else "")).get("requisition") or {}
write("QXT's budget made two round lines", ("DELETE FROM budget_lines WHERE entity_id = ? AND month = ?", (QXT, M)),
      ("DELETE FROM payments WHERE entity_id = ? AND month = ?", (QXT, M)))
for desc, amount in (("Round line one", 1000), ("Round line two", 0.1)):
    j("post", "/api/budget/lines", json={"entity_id": QXT, "month": M, "description": desc, "amount": amount})
check("with no balance there is no suggestion, and no figure to use", req() == {"buffer_pct": None, "typed": None, "suggested": None, "used": None}, req())
header(balance=400, as_at=f"{M}-03")
check("an empty buffer counts as 0%: still to pay less the balance", req() == {"buffer_pct": None, "typed": None, "suggested": 600.1, "used": 600.1}, req())
r = header(buffer_pct=5)
check("the buffer is the percentage of what is still to pay, added on top: 1,000.10 - 400 + 5% of 1,000.10, half a cent up",
      r.status_code == 200 and req() == {"buffer_pct": 5.0, "typed": None, "suggested": 650.11, "used": 650.11}, req())
check("...while the funds to request stay the exact shortfall", j("get", f"/api/budget?entity={QXT}&month={M}")["funds_to_request"] == 600.1)
header(balance=5000)
check("a suggestion is never below 0", req().get("suggested") == 0.0, req())
header(balance=400)
r = header(requisition=700)
check("a typed figure is the one used, the suggestion kept beside it", r.status_code == 200 and req() == {"buffer_pct": 5.0, "typed": 700.0, "suggested": 650.11, "used": 700.0}, req())
header(requisition="612.34")
check("...kept exactly as typed", req().get("typed") == 612.34 and q("SELECT requisition FROM budgets WHERE entity_id = ? AND month = ?", (QXT, M))[0]["requisition"] == 612.34)
for bad in (612.345, -1, "a lot", True, float("1e13"), 10 ** 400):
    r = header(requisition=bad)
    if not (r.status_code == 400 and r.get_json()["error"].startswith("Fund requisition:") and req().get("typed") == 612.34):
        break
check("a typed figure the app would have to change (more than 2 decimals, below 0, not a number) is refused, nothing changed",
      r.status_code == 400 and r.get_json()["error"].startswith("Fund requisition:") and req().get("typed") == 612.34, (bad, r.status_code, r.data[:200]))
for bad in (-0.5, 100.01, 2.125, "five", False):
    r = header(buffer_pct=bad)
    if not (r.status_code == 400 and r.get_json()["error"].startswith("Buffer:") and req().get("buffer_pct") == 5.0):
        break
check("a buffer outside 0 to 100, or with more than 2 decimals, is refused with a plain message",
      r.status_code == 400 and r.get_json()["error"].startswith("Buffer:") and req().get("buffer_pct") == 5.0, (bad, r.status_code, r.data[:200]))
check("...100 and 2.5 are taken", header(buffer_pct=100).status_code == 200 and header(buffer_pct=2.5).status_code == 200)
other = req(f"{M}-04")
check("as at another date than the balance's: no suggestion, the typed figure still shown and used",
      other == {"buffer_pct": 2.5, "typed": 612.34, "suggested": None, "used": 612.34}, other)
header(balance="")
check("with the balance cleared: no suggestion (never from a blank as 0), the typed figure still used",
      req() == {"buffer_pct": 2.5, "typed": 612.34, "suggested": None, "used": 612.34}, req())
header(requisition="", buffer_pct="")
check("both can be emptied", req() == {"buffer_pct": None, "typed": None, "suggested": None, "used": None}, req())
header(balance=400, buffer_pct=3, requisition=0)
check("a typed 0 is a figure of its own, not empty", req().get("used") == 0.0 and req().get("suggested") == 630.1, req())
# 5% of 53.50 is 2.675, which the computer keeps as a hair under it: Excel's ROUND gives 2.68, plain rounding 2.67
header(balance=53.5, buffer_pct=5, requisition="")
write("QXT's two lines made to add up to 53.50", ("UPDATE budget_lines SET amount = 53 WHERE description = 'Round line one'", ()),
      ("UPDATE budget_lines SET amount = 0.5 WHERE description = 'Round line two'", ()))
check("half a cent goes up, as Excel rounds, also where plain rounding of the computer's own figure would go down", req().get("suggested") == 2.68, req())
header(balance=400, buffer_pct=3, requisition=0)
check("a month with no stored budget has no suggestion and nothing typed",
      view(LATER, QXT).get("requisition") == {"buffer_pct": None, "typed": None, "suggested": None, "used": None}, view(LATER, QXT).get("requisition"))
bh = j("get", f"/api/audit/record/budgets/{QXT}|{M}")
labels = {f["label"] for ch in bh["changes"] for f in ch["fields"] if f["name"] in ("buffer_pct", "requisition")}
check("the budget's history names the buffer and the fund requisition", labels == {"Fund requisition buffer %", "Fund requisition"}, labels)

# ---------- the audit trail ----------
patch(line_of(NEXT, P_CON)["id"], gross=15, allowance=2, section="top")
hist = j("get", f"/api/audit/record/budget_lines/{line_of(NEXT, P_CON)['id']}")
changed = {f["label"]: f["after"] for f in hist["changes"][0]["fields"]}
check("the audit trail keeps a line's gross, allowance and section, labelled in words, the section in words",
      changed == {"Gross": 15.0, "Allowance / Insurances": 2.0, "Budget section": "Salary and claim payments"}, changed)
types_hist = j("get", f"/api/audit/record/payment_types/{types_now()['site_cost']['id']}")
moved = [f for ch in types_hist["changes"] for f in ch["fields"] if f["name"] == "budget_section" and ch["op"] == "update"]
check("...a payment type's part of the budget too",
      moved and moved[0]["label"] == "Part of the budget" and {moved[0]["before"], moved[0]["after"]} ==
      {"Salary and claim payments", "Statutory and utility payments"}, moved)
NEW_COLUMNS = {"payees": ("gross", "allowance"), "budget_lines": ("gross", "allowance", "section"),
               "budgets": ("buffer_pct", "requisition"), "payment_types": ("budget_section",)}
triggers = {t["name"]: t["sql"] for t in q("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'")}
check("...every new column is captured by the trail's triggers and has a label of its own",
      all(f"'{col}'" in triggers[f"audit_{t}_u"] and col in auditread.FIELD_LABELS for t, cols in NEW_COLUMNS.items() for col in cols),
      [(t, col) for t, cols in NEW_COLUMNS.items() for col in cols if col not in auditread.FIELD_LABELS])
check("...and the trail checks out", j("post", "/api/audit/check", json={})["ok"])

# ---------- the recurring payments' Excel ----------
write("one recurring payment's gross and allowance made distinct", ("UPDATE payees SET gross = 4600, allowance = 310 WHERE id = ?", (P_SAL,)))
ws = load_workbook(io.BytesIO(call("get", f"/api/export/recurring.xlsx?entity_id={QXS}").data)).worksheets[0]
rows = list(ws.iter_rows(values_only=True))
head = list(rows[2])
by_name = {x[0]: dict(zip(head, x)) for x in rows[3:] if x and x[0]}
row = by_name.get("Pay Alpha - test", {})
col = lambda name: head.index(name) + 1 if name in head else 0
check("the recurring payments' Excel has Gross and Allowance / Insurances, as money, beside the other fields",
      row.get("Gross") == 4600 and row.get("Allowance / Insurances") == 310 and row.get("Usual amount") == 4000
      and col("Gross") and ws.cell(row=4, column=col("Gross")).number_format == "#,##0.00"
      and ws.cell(row=4, column=col("Allowance / Insurances")).number_format == "#,##0.00", (head, row))
check("...the dates still in date format",
      ws.cell(row=4, column=col("Start date")).number_format == "yyyy-mm-dd" and ws.cell(row=4, column=col("Last day")).number_format == "yyyy-mm-dd")

# ---------- the setup file ----------
write("the type the company added moved to the top", ("UPDATE payment_types SET budget_section = 'top' WHERE key = 'water_bill'", ()))
file = json.loads(call("get", "/api/setup/export?what=full&payees=1").data)
byk = {t["key"]: t for t in file["payment_types"]}
alpha = next(p for p in file["payees"] if p["name"] == "Pay Alpha - test")
check("the setup file carries each payment type's part of the budget",
      byk["water_bill"].get("budget_section") == "top" and byk["rental"].get("budget_section") == "bottom" and byk["salary"].get("budget_section") == "top", byk["water_bill"])
check("...and the recurring payments' gross and allowance", (alpha.get("gross"), alpha.get("allowance")) == (4600, 310), alpha)


def imported(data, name):
    src, out = tmp / f"{name}.json", tmp / f"{name}-held.json"
    src.write_text(json.dumps(data), encoding="utf-8")
    res = subprocess.run([sys.executable, "-m", "synthetic_tests.budget_sheet_fields_test", "--import", str(src), str(out)],
                         capture_output=True, text=True, timeout=240, cwd=str(Path(__file__).resolve().parent.parent))
    assert res.returncode == 0, res.stderr[-2000:]
    return json.loads(out.read_text(encoding="utf-8"))


held = imported(file, "full")
t = {x["key"]: x for x in held["types"]}
p = {x["name"]: x for x in held["payees"]}
check("imported into new records, both come back", held["status"] == 200 and t["water_bill"]["budget_section"] == "top"
      and t["salary"]["budget_section"] == "top" and (p["Pay Alpha - test"]["gross"], p["Pay Alpha - test"]["allowance"]) == (4600, 310),
      (held["status"], held["answer"]))
older = copy.deepcopy(file)
older["records_version"] = 41
for x in older["payment_types"]:
    x.pop("budget_section", None)
for x in older["payees"]:
    x.pop("gross", None), x.pop("allowance", None)
held = imported(older, "older")
t = {x["key"]: x for x in held["types"]}
p = {x["name"]: x for x in held["payees"]}
check("a setup file made before update 42 imports: no gross or allowance",
      held["status"] == 200 and (p["Pay Alpha - test"]["gross"], p["Pay Alpha - test"]["allowance"]) == (None, None), (held["status"], held["answer"]))
check("...the types the app has keep their parts, and the added ones go at the bottom",
      t["salary"]["budget_section"] == "top" and t["utility"]["budget_section"] == "bottom" and t["claim"]["budget_section"] == "top"
      and t["water_bill"]["budget_section"] == "bottom" and t["receipt"]["budget_section"] is None, {k: v["budget_section"] for k, v in t.items()})
moved_file = copy.deepcopy(file)
for x in moved_file["payment_types"]:
    if x["key"] == "salary":
        x["budget_section"] = "bottom"
    if x["key"] == "claim":
        x["budget_section"] = None
held = imported(moved_file, "moved")
t = {x["key"]: x for x in held["types"]}
check("...a part the file gives replaces the new install's, and an empty one leaves it",
      held["status"] == 200 and t["salary"]["budget_section"] == "bottom" and t["claim"]["budget_section"] == "top",
      (held["status"], held["answer"], {k: v["budget_section"] for k, v in t.items()}))

shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\nbudget_sheet_fields_test: all passed")
