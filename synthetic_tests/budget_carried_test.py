"""The note on a budget line's carried gross and allowance (budget follow-up 1), on made-up records only, through the real
routes. A line's Gross and Allowance / Insurances are information only (they enter no total, balance, requisition or status).
The app copies them onto a line from a recurring payment; when a line was linked to the wrong person's payment, so took that
person's, and is then moved to a payment added by hand (of no recurring payment), it keeps them, and nothing said whose they
are. GET /api/budget now gives such a line `carried_from`, the name of the recurring payment, and only such a line. It checks:
  - the key is there exactly while the line holds figures the app carried from its recurring payment (they are the two it
    holds now), the line still counts as that one's, and its payment is of no recurring payment (or it has none): the wrong
    link moved to a payment added by hand, and a payment deleted, added again by hand and linked, with Link to line or the
    Payment box; never on a line on its own recurring payment's payment, on a typed line, or on figures typed or changed;
  - it goes when either figure is typed (or emptied), when the line is linked to a payment of a recurring payment (which
    then gives its figures as before), and after Clear;
  - Clear (PATCH clear_carried) empties the two figures and takes the line off that recurring payment, changes no payment and
    no total, leaves a trail entry in plain labels and a line in the activity log, does nothing a second time, and refuses
    (leaving everything as it is) when the figures were typed or changed since the page was read;
  - after Clear the recurring payment's saved figures never put them back, nor does its own payment added to the month, and
    next month's copy takes the line's own figures or none, never the old recurring payment's; one never cleared still does;
  - two companies with recurring payments of the same name don't mix; a month marked as filed is still never filled;
  - the key reaches nothing but GET /api/budget (not Next up, not the Overview), and has no amount or bank detail.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_carried_test
"""
import json
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-carried-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "ZKA", "name": "Zinnwald Kiln Sdn Bhd", "accounts": [{"label": "Kiln daily", "bank": "Sample Bank", "number": "000-711"}]},
    {"code": "ZKB", "name": "Zinnwald Kettle Sdn Bhd", "accounts": [{"label": "Kettle daily", "bank": "Sample Bank", "number": "000-712"}]},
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


def call(method, path, **kw):
    return getattr(client, method)(BASE + path, headers=H, **kw)


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:600])
    return r.get_json()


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


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {e["code"]: e["accounts"][0]["id"] for e in meta["entities"]}
ZKA, ZKB = IDS["ZKA"], IDS["ZKB"]
CODE = {ZKA: "ZKA", ZKB: "ZKB"}
M = db.current_cycle()
NEXT = db.shift_month(M, 1)
day = lambda d, m=M: f"{m}-{d:02d}"


def payee(eid, name, cat="salary", **more):
    return j("post", "/api/payees", json={"entity_id": eid, "name": name, "desc_template": name, "category": cat, "amount": 100,
                                          "due_day": 15, "month_offset": 0, "account_id": ACCT[CODE[eid]], **more})["id"]


def hand_payment(eid, desc, cat="salary", amount=100, month=M):
    """A payment added by hand: of no recurring payment."""
    return j("post", "/api/payments", json={"entity_id": eid, "month": month, "description": desc, "category": cat, "amount": amount,
                                            "account_id": ACCT[CODE[eid]], "due_date": day(20, month)})["id"]


def of_payee(eid, payee_id, desc):
    """A payment of the month that is of a recurring payment, with no line of its own yet."""
    pid = hand_payment(eid, desc)
    write("the payment is of a recurring payment", ("UPDATE payments SET payee_id = ? WHERE id = ?", (payee_id, pid)))
    return pid


R_A = payee(ZKA, "Odalys Mintern - sample", gross=5400, allowance=210)
R_B = payee(ZKA, "Fenwick Ardley - sample", gross=7300, allowance=95)
R_N = payee(ZKA, "Pellam Ouse - sample")  # no figures
R_X = payee(ZKB, "Odalys Mintern - sample", gross=1111, allowance=22)  # the same name in the other company
for e in (ZKA, ZKB):
    j("post", "/api/months/open", json={"entity_id": e, "month": M})
j("post", "/api/budget/setup", json={"entity_id": ZKA, "month": M})
j("post", "/api/budget/setup", json={"entity_id": ZKB, "month": M})
PAY = {p["payee_id"]: p["id"] for p in q("SELECT id, payee_id FROM payments WHERE month = ? AND payee_id IS NOT NULL", (M,))}
view = lambda eid=ZKA, m=M: j("get", f"/api/budget?entity={eid}&month={m}")
line_by = lambda lid, eid=ZKA, m=M: next((x for x in view(eid, m)["lines"] if x["id"] == lid), {})
row = lambda lid: q("SELECT * FROM budget_lines WHERE id = ?", (lid,))[0]
figs = lambda lid: (row(lid)["gross"], row(lid)["allowance"])
noted = lambda lid, eid=ZKA, m=M: line_by(lid, eid, m).get("carried_from")


def patch(lid, **fields):
    return call("patch", f"/api/budget/lines/{lid}", json=fields)


def ok(lid, **fields):
    r = patch(lid, **fields)
    assert r.status_code == 200, (fields, r.status_code, r.data[:400])


def new_line(desc, eid=ZKA, month=M, **more):
    return j("post", "/api/budget/lines", json={"entity_id": eid, "month": month, "description": desc, "amount": 100, "currency": "MYR", **more})["result"]


def wrongly_linked(desc):
    """A typed line linked to Fenwick's payment by mistake, so it took his figures, then moved to a payment added by hand."""
    lid = new_line(desc)
    ok(lid, payment_id=of_payee(ZKA, R_B, "Fenwick pay for " + desc))
    return lid


# ---------- the lines made from the month's payments carry no note ----------
lines = {x["description"]: x for x in view()["lines"]}
check("a line on its own recurring payment's payment has its figures and no note",
      all("carried_from" not in x for x in view()["lines"]) and len(lines) == 3
      and (lines["Odalys Mintern - sample"]["gross"], lines["Odalys Mintern - sample"]["allowance"]) == (5400, 210), lines)
t = new_line("A typed line - sample")
check("a typed line has no note", noted(t) is None and "carried_from" not in line_by(t), line_by(t))

# ---------- the wrong link, moved to a payment added by hand ----------
hand1, hand2 = hand_payment(ZKA, "Hand one - sample"), hand_payment(ZKA, "Hand two - sample")
w = wrongly_linked("Wrongly linked - sample")
check("a line linked to a payment of a recurring payment shows no note while it is on it",
      figs(w) == (7300, 95) and noted(w) is None, (figs(w), line_by(w)))
before_wrong = view()
ok(w, payment_id=hand1)
check("moved to a payment added by hand it keeps the figures and the page is told whose they came from",
      figs(w) == (7300, 95) and row(w)["payee_id"] == R_B and noted(w) == "Fenwick Ardley - sample" and row(w)["payment_id"] == hand1,
      (row(w), line_by(w)))
check("...the key is a name and nothing more: no pay amount or bank detail in it, and only on that line",
      isinstance(noted(w), str) and [x["id"] for x in view()["lines"] if "carried_from" in x] == [w], [x for x in view()["lines"] if "carried_from" in x])
ok(w, payment_id=hand2)
on_two = noted(w)
ok(w, payment_id=None)
on_none = noted(w)
ok(w, payment_id=hand1)
check("...and on to another payment added by hand, or on none, it is still said",
      on_two == "Fenwick Ardley - sample" and on_none == "Fenwick Ardley - sample" and noted(w) == "Fenwick Ardley - sample", (on_two, on_none, line_by(w)))

# ---------- it goes when a person types either figure ----------
for what, fields in (("gross", {"gross": 7301}), ("allowance", {"allowance": 96}), ("gross emptied", {"gross": None}), ("allowance emptied", {"allowance": ""})):
    lid = wrongly_linked("Typed over - " + what)
    ok(lid, payment_id=hand_payment(ZKA, "Hand for " + what))
    was = noted(lid)
    ok(lid, **fields)
    check(f"the note goes when a person types or changes {what}", was == "Fenwick Ardley - sample" and noted(lid) is None, (was, line_by(lid)))
    ok(lid, payment_id=None)
    check(f"...and stays gone on that line ({what})", noted(lid) is None, line_by(lid))

# ---------- it goes when the line is linked to a payment of a recurring payment ----------
l1 = wrongly_linked("Linked on - one")
ok(l1, payment_id=hand_payment(ZKA, "Hand three - sample"))
check("(a line with a note, to be linked on)", noted(l1) == "Fenwick Ardley - sample")
ok(l1, payment_id=of_payee(ZKA, R_A, "Odalys pay for the linked line"))
check("linked to a payment of another recurring payment it takes that one's figures and has no note",
      figs(l1) == (5400, 210) and row(l1)["payee_id"] == R_A and noted(l1) is None, (row(l1), line_by(l1)))
ok(l1, payment_id=hand_payment(ZKA, "Hand four - sample"))
check("...and on a payment added by hand again, it is that one's and says so", noted(l1) == "Odalys Mintern - sample", line_by(l1))
ok(l1, payment_id=of_payee(ZKA, R_N, "Pellam pay for the linked line"))
check("...linked to a payment of a recurring payment that has no figures, the line has none and no note",
      figs(l1) == (None, None) and noted(l1) is None, (row(l1), line_by(l1)))

# ---------- a payment deleted, added again by hand and linked ----------
dl = j("post", "/api/budget/lines", json={"entity_id": ZKA, "month": M, "payment_id": hand_payment(ZKA, "Throwaway - sample")})["result"]
write("the line made from a payment of Odalys's recurring payment", ("UPDATE budget_lines SET payee_id = ?, gross = 5400, allowance = 210 WHERE id = ?", (R_A, dl)))
check("(a line of a recurring payment on a payment that is then deleted)", noted(dl) == "Odalys Mintern - sample", line_by(dl))
j("delete", f"/api/payments/{row(dl)['payment_id']}")
check("a line whose payment was deleted still holds the figures and is said to carry them",
      row(dl)["payment_id"] is None and figs(dl) == (5400, 210) and noted(dl) == "Odalys Mintern - sample", (row(dl), line_by(dl)))
again = hand_payment(ZKA, "Throwaway again - sample")
ok(dl, payment_id=again, if_unlinked=True)
check("...added again by hand and linked with Link to line it keeps them (never blanked) and the note stays",
      figs(dl) == (5400, 210) and row(dl)["payment_id"] == again and noted(dl) == "Odalys Mintern - sample", (row(dl), line_by(dl)))

# ---------- Clear ----------
v0 = view()
audit_before = len(j("get", f"/api/audit/record/budget_lines/{w}")["changes"])
logs_before = len(q("SELECT * FROM activity WHERE what LIKE '%cleared the gross and allowance%'"))
r = patch(w, clear_carried=True)
check("Clear is accepted", r.status_code == 200, r.data[:300])
v1 = view()
check("Clear empties Gross and Allowance, and the line is no longer that recurring payment's, still on its payment",
      figs(w) == (None, None) and row(w)["payee_id"] is None and row(w)["payment_id"] == hand1 and noted(w) is None, row(w))
strip = lambda d: {k: v for k, v in d.items() if k in ("totals", "sums", "funds_to_request", "already_paid", "requisition", "double_counts")}
check("...no total, balance, funds figure, status or requisition changes",
      strip(v0) == strip(v1) and [(x["id"], x["status"], x["net"], x["amount"], x["paid"], x["budgeted"]) for x in v0["lines"]]
      == [(x["id"], x["status"], x["net"], x["amount"], x["paid"], x["budgeted"]) for x in v1["lines"]], (strip(v0), strip(v1)))
hist = j("get", f"/api/audit/record/budget_lines/{w}")
fields = {f["label"]: (f["before"], f["after"]) for f in hist["changes"][0]["fields"]}
check("...the audit trail records it with the plain labels",
      len(hist["changes"]) == audit_before + 1 and set(fields) == {"Gross", "Allowance / Insurances", "Recurring payment"}
      and fields["Gross"] == (7300.0, None) and fields["Allowance / Insurances"] == (95.0, None), (hist["changes"][0], fields))
check("...and the activity log says it in words",
      len(q("SELECT * FROM activity WHERE what LIKE '%cleared the gross and allowance%Fenwick Ardley - sample%'")) == logs_before + 1, q("SELECT what FROM activity ORDER BY id DESC LIMIT 3"))
n_trail = len(j("get", f"/api/audit/record/budget_lines/{w}")["changes"])
r = patch(w, clear_carried=True)
check("pressed again (another tab, or an answer that was lost) it does nothing and writes nothing",
      r.status_code == 200 and len(j("get", f"/api/audit/record/budget_lines/{w}")["changes"]) == n_trail and figs(w) == (None, None), r.data[:300])
check("a payment is never changed by it", q("SELECT amount, payee_id, description FROM payments WHERE id = ?", (hand1,))[0] == {"amount": 100.0, "payee_id": None, "description": "Hand one - sample"})
j("post", "/api/audit/check", json={})

# ...refused when the figures were typed or changed since the page was read
s1 = wrongly_linked("Typed since - sample")
ok(s1, payment_id=hand_payment(ZKA, "Hand five - sample"))
ok(s1, gross=8000)  # typed in another tab: the page still on show says they are Fenwick's
r = patch(s1, clear_carried=True)
check("Clear refused with a plain message when the figures were typed or changed since, and nothing changed",
      r.status_code == 400 and "changed since this page was read" in r.get_json()["error"] and figs(s1) == (8000, 95) and row(s1)["payee_id"] == R_B,
      (r.status_code, r.data[:300], row(s1)))
s2 = new_line("Typed figures - sample", gross=None)
ok(s2, gross=12, allowance=3)
r = patch(s2, clear_carried=True)
check("...also on a typed line of no recurring payment", r.status_code == 400 and figs(s2) == (12, 3), (r.data[:300], row(s2)))
r = patch(l1, clear_carried=True)
check("...and on a line with no figures nothing is done, and no error", r.status_code == 200 and figs(l1) == (None, None), r.data[:300])
own = next(x["id"] for x in view()["lines"] if x["description"] == "Odalys Mintern - sample" and x["payment_id"] == PAY[R_A])
r = patch(own, clear_carried=True)
check("...nor on a line on its own recurring payment's payment, whose figures are the recurring payment's", r.status_code == 400 and figs(own) == (5400, 210), (r.data[:300], row(own)))
r = patch(w, clear_carried=True, description="Renamed - sample")
check("Clear sent with something else changes nothing else", row(w)["description"] == "Wrongly linked - sample", row(w))

# ---------- after Clear nothing puts the figures back ----------
before_fill = figs(w)
write("Fenwick's recurring payment given other figures", ("UPDATE payees SET gross = 7400, allowance = 99 WHERE id = ?", (R_B,)))
r = call("post", "/api/payees", json={"id": R_B, "entity_id": ZKA, "name": "Fenwick Ardley - sample", "category": "salary", "gross": 7500, "allowance": 101})
check("a save on the recurring payment that changes its figures doesn't fill the line again",
      r.status_code == 200 and before_fill == (None, None) and figs(w) == (None, None) and row(w)["payee_id"] is None, (r.data[:300], row(w)))
nw = new_line("Cleared and unlinked - sample")
write("a line of Fenwick's, with his figures, on no payment", ("UPDATE budget_lines SET payee_id = ?, gross = 7500, allowance = 101 WHERE id = ?", (R_B, nw)))
check("(a line on no payment with Fenwick's figures)", noted(nw) == "Fenwick Ardley - sample", line_by(nw))
ok(nw, clear_carried=True)
call("post", "/api/payees", json={"id": R_B, "entity_id": ZKA, "name": "Fenwick Ardley - sample", "category": "salary", "gross": 7600, "allowance": 105})
check("...a line on no payment, cleared, isn't filled by a change of the recurring payment's figures either",
      figs(nw) == (None, None) and row(nw)["payee_id"] is None, row(nw))

# ---------- next month's copy ----------
keeper = wrongly_linked("Never cleared - sample")
ok(keeper, payment_id=hand_payment(ZKA, "Hand six - sample"))
typed_after = wrongly_linked("Cleared then typed - sample")
ok(typed_after, payment_id=hand_payment(ZKA, "Hand seven - sample"))
ok(typed_after, clear_carried=True)
ok(typed_after, gross=910, allowance=11)
j("post", "/api/budget/setup", json={"entity_id": ZKA, "month": NEXT})
nxt = {x["description"]: x for x in view(ZKA, NEXT)["lines"]}
copy_of = lambda d: nxt.get(d, {})
check("next month's copy of a cleared line takes none of the old recurring payment's figures, and the line is of none",
      (copy_of("Wrongly linked - sample").get("gross"), copy_of("Wrongly linked - sample").get("allowance")) == (None, None)
      and copy_of("Wrongly linked - sample").get("payee_id") is None and "carried_from" not in copy_of("Wrongly linked - sample"), copy_of("Wrongly linked - sample"))
check("...a cleared line whose figures a person then typed copies those, which are no recurring payment's",
      (copy_of("Cleared then typed - sample").get("gross"), copy_of("Cleared then typed - sample").get("allowance")) == (910, 11)
      and "carried_from" not in copy_of("Cleared then typed - sample"), copy_of("Cleared then typed - sample"))
check("...while a line never cleared is copied with its recurring payment's figures, as before, and said to carry them",
      (copy_of("Never cleared - sample").get("gross"), copy_of("Never cleared - sample").get("allowance")) == (7600, 105)
      and copy_of("Never cleared - sample").get("carried_from") == "Fenwick Ardley - sample", copy_of("Never cleared - sample"))
# the app's own link to payments that appear in the next month
cleared_next = copy_of("Wrongly linked - sample")["id"]
j("post", f"/api/payees/{R_B}/add-to-month", json={"month": NEXT})
budget_link = q("SELECT * FROM budget_lines WHERE id = ?", (cleared_next,))[0]
check("...and a payment of Fenwick's recurring payment added later isn't linked to a cleared line by his name, and brings no figures to it",
      budget_link["payment_id"] is None and (budget_link["gross"], budget_link["allowance"]) == (None, None), budget_link)

# ---------- two companies ----------
hx = hand_payment(ZKB, "Hand elsewhere - sample")
xw = new_line("Other company wrong - sample", ZKB)
ok(xw, payment_id=of_payee(ZKB, R_X, "Odalys pay in the other company"))
ok(xw, payment_id=hx)
check("a recurring payment of the same name in another company is told apart: each line says its own",
      noted(xw, ZKB) == "Odalys Mintern - sample" and figs(xw) == (1111, 22), (row(xw), line_by(xw, ZKB)))
ow = wrongly_linked("Other company control - sample")
ok(ow, payment_id=hand_payment(ZKA, "Hand eight - sample"))
ok(ow, clear_carried=True)
check("...clearing a line in one company leaves the other's alone",
      noted(xw, ZKB) == "Odalys Mintern - sample" and figs(xw) == (1111, 22) and row(xw)["payee_id"] == R_X, row(xw))
check("...and neither company's page names the other's lines", all(x["id"] != xw for x in view(ZKA)["lines"]) and all(x["id"] != ow for x in view(ZKB)["lines"]))
call("post", "/api/payees", json={"id": R_X, "entity_id": ZKB, "name": "Odalys Mintern - sample", "category": "salary", "gross": 1200, "allowance": 25})
check("a change of its figures makes the line's, now unlike them, count as typed: no note, figures kept",
      noted(xw, ZKB) is None and figs(xw) == (1111, 22), (row(xw), line_by(xw, ZKB)))

# ---------- a month marked as filed ----------
fl = wrongly_linked("Filed - sample")
ok(fl, payment_id=hand_payment(ZKA, "Hand nine - sample"))
blank_filed = new_line("Filed blank - sample")
write("a blank line of Odalys's in the month about to be filed", ("UPDATE budget_lines SET payee_id = ? WHERE id = ?", (R_A, blank_filed)))
fl_figs = figs(fl)
j("post", "/api/months/close", json={"entity_id": ZKA, "month": M, "closed": True})
check("a month marked as filed still shows the note", noted(fl) == "Fenwick Ardley - sample", line_by(fl))
r = patch(fl, clear_carried=True)
check("...but its Clear is refused, as any change to a filed month's budget is, and the figures stay",
      r.status_code == 400 and "is filed" in (r.get_json() or {}).get("error", "") and figs(fl) == fl_figs, (r.status_code, row(fl)))
call("post", "/api/payees", json={"id": R_A, "entity_id": ZKA, "name": "Odalys Mintern - sample", "category": "salary", "gross": 5500, "allowance": 215})
check("...and a change of a recurring payment's figures still never fills a line of a filed month",
      figs(blank_filed) == (None, None) and figs(fl) == fl_figs, (row(blank_filed), row(fl)))
j("post", "/api/months/close", json={"entity_id": ZKA, "month": M, "closed": False})
call("post", "/api/payees", json={"id": R_A, "entity_id": ZKA, "name": "Odalys Mintern - sample", "category": "salary", "gross": 5600, "allowance": 216})
check("...though one of an open month, of the recurring payment, is filled as before", figs(blank_filed) == (5600, 216), row(blank_filed))

# ---------- the key goes nowhere else ----------
page_text = json.dumps(j("get", f"/api/next?entity_id={ZKA}"))
over = json.dumps(j("get", f"/api/overview?month={M}"))
check("the key and the name it carries reach neither Next up nor the Overview", "carried_from" not in page_text and "carried_from" not in over, over[:200])

shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\nbudget_carried_test: all passed")
