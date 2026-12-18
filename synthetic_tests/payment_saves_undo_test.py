"""Undo of the Recurring, Budget line, payment and bank line saves that had none (batch 7 C2, owner: "add undo"), on made-up
records only.

Checks, through the app's own routes:
- a recurring payment added, saved, stopped, used again and deleted, and its salary advance added, saved and removed, each offer an
  Undo (hrp/undo.py's kind payee.saved), and the Undo puts back the recurring payment and the months' payments it brought into
  line, byte for byte (each row's json_object as the audit trail records it); one added is taken off again with its payments;
- a budget line added, changed, linked to a payment and deleted (one, and several) each offer one (budget.line), put back byte for byte;
- a payment's amount (with its account lines following it), its amount confirmed (an estimate no more), its bank account, its type,
  and its description and due date each offer one (payment.changed), put back byte for byte, account lines too;
- a bank line already explained, explained again (linked to a payment, or Create payment), offers one (line.reexplained): the line,
  its links and the payment's paid date are back as explained before, a payment it made is removed again;
- the Undo is refused, with nothing changed, once a record the save wrote was changed again since, once something was put on a
  payment the save made (a document), and once a month it touches is filed since (a bank line's statement month too); it works
  again once the month is reopened, within the 2 minutes;
- the hash chain checks out and every record agrees with the trail (auditread.replay).

Run: .venv\\Scripts\\python -m synthetic_tests.payment_saves_undo_test
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-payment-saves-undo-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import audit, auditread, config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "KOB", "name": "Kestrel Ombak Sdn Bhd", "accounts": [{"label": "Ombak current", "bank": "Sample Bank", "number": "000-118822-01"},
                                                                {"label": "Ombak payroll", "bank": "Sample Bank", "number": "000-118822-04"}]},
]}), encoding="utf-8")
db.init()

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail:
            print("     " + str(detail)[:900])


client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def j(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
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
    con = db.connect()
    con.arm("user", "test: " + why)
    out = [con.execute(sql, args).lastrowid for sql, args in statements]
    con.commit()
    con.disarm()
    con.close()
    return out


def snap(*tables):
    con = db.connect()
    try:
        out = {}
        for t in tables:
            key, _, obj = audit._exprs(con, t, "X")
            out[t] = {k: v for k, v in con.execute(f"SELECT {key}, {obj} FROM {audit._q(t)} AS X")}
        return out
    finally:
        con.close()


def last_tx():
    return q("SELECT * FROM audit_tx ORDER BY id DESC LIMIT 1")[0]


def offered(label, r, kind):
    u = (r or {}).get("undo") or {}
    off = q("SELECT * FROM undo_offers WHERE id = ?", ((u.get("offers") or [""])[0],))
    ok = bool(off) and off[0]["kind"] == kind and off[0]["token"] == last_tx()["token"]
    check(f"{label}: an Undo is offered ({kind}), for the entry that holds the change", ok,
          (r, off, q("SELECT tbl, op, row_key FROM audit_row WHERE token = ?", (last_tx()["token"],))))
    return u.get("offers") or []


def undo_ok(label, offers, words=None):
    r = client.post(BASE + "/api/undo", headers=H, json={"offers": offers})
    body = r.get_json() or {}
    u = last_tx()
    check(f"{label}: undone as an entry of its own, by the undo route", r.status_code == 200 and u["route"] == "/api/undo"
          and body.get("entry") == u["id"], (r.status_code, body, dict(u)))
    if words:
        check(f"{label}: the words say what was put back", (body.get("words") or "").startswith(words), body.get("words"))
    return body


def undo_refused(label, offers, says):
    r = client.post(BASE + "/api/undo", headers=H, json={"offers": offers})
    body = r.get_json() or {}
    check(f"{label}: the Undo is refused, saying why, and nothing was changed",
          r.status_code >= 400 and says in body.get("error", "") and body["error"].endswith("Nothing was changed."), (r.status_code, body))


def file_month(month, closed):
    j("post", "/api/months/close", json={"entity_id": KOB, "month": month, "closed": closed})


meta = j("get", "/api/meta")
KOB = meta["entities"][0]["id"]
A1, A2 = (a["id"] for a in meta["entities"][0]["accounts"])
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"
j("post", "/api/months/open", json={"entity_id": KOB, "month": M})
DOC = ("INSERT INTO documents (payment_id, entity_id, month, doc_type, original_name, stored_path, sha256, size, uploaded_at) "
       "VALUES (?, ?, ?, ?, ?, 'made-up.pdf', 'made-up', 1, ?)")
REC = ("payees", "advances", "payments", "budget_lines", "payment_lines")

# ---------- payee.saved: a recurring payment added, with the month's payment it brought in ----------
before = snap(*REC)
body = {"entity_id": KOB, "name": "Sample Window Washing", "desc_template": "Sample windows {month}", "category": "utility",
        "amount": 120, "due_day": 15, "account_id": A1}
r = j("post", "/api/payees", json=body)
PY = r["id"]
check("payee.saved (added): the month set up got its payment", q("SELECT 1 FROM payments WHERE payee_id = ? AND month = ?", (PY, M)) != [])
MADE = q("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (PY, M))[0]["id"]
offers = offered("payee.saved (added)", r, "payee.saved")
u = undo_ok("payee.saved (added)", offers, "Sample Window Washing is taken off again")
check("payee.saved (added): the recurring payment and its month's payment are gone, the rest byte for byte", snap(*REC) == before)
# review C2: the number of the payment the Undo took off is cancelled saying why, not "Removed (no reason recorded)"
vn = q("SELECT cancel_reason FROM voucher_numbers WHERE payment_id = ? AND cancelled_at IS NOT NULL", (MADE,))
check("payee.saved (added): the voucher number of the payment taken off is cancelled saying it was the Undo",
      [v["cancel_reason"] for v in vn] == ["Removed: Undo of the recurring payment saved"], vn)
check("...and the page is told the record is gone", u.get("gone") is True, u)

# saved: a new amount, the month's payment following it
PY = j("post", "/api/payees", json=body)["id"]
PAY = q("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (PY, M))[0]["id"]
before = snap(*REC)
r = j("post", "/api/payees", json={**body, "id": PY, "amount": 135, "notes": "A made-up note"})
check("payee.saved (saved): the month's payment follows the new amount", q("SELECT amount FROM payments WHERE id = ?", (PAY,))[0]["amount"] == 135)
offers = offered("payee.saved (saved)", r, "payee.saved")
undo_ok("payee.saved (saved)", offers, "Sample Window Washing is back as it was")
check("payee.saved (saved): the recurring payment and the month's payment are back as they were, byte for byte", snap(*REC) == before)

# changed since: refused
r = j("post", "/api/payees", json={**body, "id": PY, "amount": 140})
offers = offered("payee.saved (saved again)", r, "payee.saved")
j("patch", f"/api/payments/{PAY}", json={"notes": "Changed by hand since"})
undo_refused("payee.saved, the month's payment changed since", offers, "changed again since")
check("...the amount stays as saved", q("SELECT amount FROM payees WHERE id = ?", (PY,))[0]["amount"] == 140)

# filed since: refused, then undone once reopened
before = snap(*REC)
r = j("post", "/api/payees", json={**body, "id": PY, "amount": 150})
offers = offered("payee.saved (amount)", r, "payee.saved")
file_month(M, True)
undo_refused("payee.saved, its month's payment's month filed since", offers, "is filed for KOB")
file_month(M, False)
undo_ok("payee.saved, the month reopened", offers)
check("payee.saved: back as it was once the month was reopened, byte for byte", snap(*REC) == before)

# stopped and used again
before = snap(*REC)
r = j("post", f"/api/payees/{PY}/stop", json={"reason": "A made-up reason"})
offers = offered("payee.saved (stopped)", r, "payee.saved")
undo_ok("payee.saved (stopped)", offers)
check("payee.saved (stopped): in use again, its month's payment as it was, byte for byte", snap(*REC) == before)
j("post", f"/api/payees/{PY}/stop", json={"reason": "A made-up reason"})
before = snap(*REC)
r = j("post", f"/api/payees/{PY}/use", json={"reason": "A made-up reason"})
offers = offered("payee.saved (used again)", r, "payee.saved")
undo_ok("payee.saved (used again)", offers)
check("payee.saved (used again): stopped again, byte for byte", snap(*REC) == before)
j("post", f"/api/payees/{PY}/use", json={"reason": "A made-up reason"})

# a salary advance added, saved, removed
SAL = j("post", "/api/payees", json={"entity_id": KOB, "name": "Sample Staff Wages", "desc_template": "Sample wages {month}", "category": "salary",
                                     "amount": 2000, "due_day": 25, "account_id": A1})["id"]
before = snap(*REC)
r = j("post", f"/api/payees/{SAL}/advances", json={"monthly_deduction": 100, "start_month": M, "end_month": db.shift_month(M, 2), "note": "A made-up advance"})
AID = r["advance"]["id"]
offers = offered("payee.saved (advance added)", r, "payee.saved")
undo_ok("payee.saved (advance added)", offers)
check("payee.saved (advance added): the advance is gone and the month's wages as they were, byte for byte", snap(*REC) == before)
AID = j("post", f"/api/payees/{SAL}/advances", json={"monthly_deduction": 100, "start_month": M, "end_month": db.shift_month(M, 2)})["advance"]["id"]
before = snap(*REC)
r = j("patch", f"/api/advances/{AID}", json={"monthly_deduction": 150})
offers = offered("payee.saved (advance saved)", r, "payee.saved")
undo_ok("payee.saved (advance saved)", offers)
check("payee.saved (advance saved): back as it was, byte for byte", snap(*REC) == before)
before = snap(*REC)
r = j("delete", f"/api/advances/{AID}", json={"reason": "A made-up reason"})
offers = offered("payee.saved (advance removed)", r, "payee.saved")
undo_ok("payee.saved (advance removed)", offers)
check("payee.saved (advance removed): the advance is back, byte for byte", snap(*REC) == before)

# deleted (one nothing uses) and put back
GONE = j("post", "/api/payees", json={**body, "name": "Sample Pest Control", "desc_template": "Sample pest control {month}"})["id"]
for p in q("SELECT id FROM payments WHERE payee_id = ?", (GONE,)):
    j("delete", f"/api/payments/{p['id']}")
before = snap(*REC)
r = j("delete", f"/api/payees/{GONE}", json={"reason": "A made-up reason"})
offers = offered("payee.saved (deleted)", r, "payee.saved")
undo_ok("payee.saved (deleted)", offers, "Sample Pest Control is back as it was")
check("payee.saved (deleted): the recurring payment is back with its own id, byte for byte", snap(*REC) == before)

# a document put on the payment it made since: refused
r = j("post", "/api/payees", json={**body, "name": "Sample Plant Hire", "desc_template": "Sample plant hire {month}"})
offers = offered("payee.saved (added, again)", r, "payee.saved")
made = q("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (r["id"], M))[0]["id"]
write("a made-up document on the payment", (DOC, (made, KOB, M, "invoice", "x.pdf", db.now())))
undo_refused("payee.saved (added), a document put on its payment since", offers, "Something was put on this payment since")
check("...the recurring payment and its payment stay", q("SELECT 1 FROM payments WHERE id = ?", (made,)) != [])

# ---------- budget.line ----------
BUD = ("budget_lines", "budgets", "payments")
j("post", "/api/budget/setup", json={"entity_id": KOB, "month": M})
before = snap(*BUD)
r = j("post", "/api/budget/lines", json={"entity_id": KOB, "month": M, "description": "Sample toner", "amount": 80, "currency": "MYR"})
LID = r["result"]
offers = offered("budget.line (added)", r, "budget.line")
u = undo_ok("budget.line (added)", offers, "The budget line Sample toner is taken off again")
check("budget.line (added): the line is gone, byte for byte", snap(*BUD) == before and u.get("gone") is True, u)
LID = j("post", "/api/budget/lines", json={"entity_id": KOB, "month": M, "description": "Sample toner", "amount": 80, "currency": "MYR"})["result"]
before = snap(*BUD)
r = j("patch", f"/api/budget/lines/{LID}", json={"amount": 95})
offers = offered("budget.line (amount)", r, "budget.line")
undo_ok("budget.line (amount)", offers, "The budget line Sample toner is back as it was")
check("budget.line (amount): the amount is back, byte for byte", snap(*BUD) == before)
OWN = j("post", "/api/payments", json={"entity_id": KOB, "month": M, "description": "Sample ink", "category": "other", "amount": 30,
                                       "account_id": A1, "due_date": day(18)})["id"]
q_line = q("SELECT id FROM budget_lines WHERE payment_id = ?", (OWN,))
if q_line:  # the app may have put it on a line of its own: taken off it so it can be linked
    j("delete", f"/api/budget/lines/{q_line[0]['id']}")
before = snap(*BUD)
r = j("patch", f"/api/budget/lines/{LID}", json={"payment_id": OWN})
offers = offered("budget.line (linked)", r, "budget.line")
undo_ok("budget.line (linked)", offers)
check("budget.line (linked): on no payment again, byte for byte", snap(*BUD) == before)
L2 = j("post", "/api/budget/lines", json={"entity_id": KOB, "month": M, "description": "Sample paper", "amount": 20, "currency": "MYR"})["result"]
before = snap(*BUD)
r = j("delete", f"/api/budget/lines/{LID}")
offers = offered("budget.line (deleted)", r, "budget.line")
undo_ok("budget.line (deleted)", offers, "The budget line is back as it was")
check("budget.line (deleted): the line is back with its own id, byte for byte", snap(*BUD) == before)
r = j("post", "/api/budget/lines/delete", json={"ids": [LID, L2]})
offers = offered("budget.line (two deleted)", r, "budget.line")
undo_ok("budget.line (two deleted)", offers, "The 2 budget lines are back as they were")
check("budget.line (two deleted): both lines are back, byte for byte", snap(*BUD) == before)
r = j("patch", f"/api/budget/lines/{LID}", json={"amount": 99})
offers = offered("budget.line (amount, again)", r, "budget.line")
file_month(M, True)
undo_refused("budget.line, its month filed since", offers, "is filed for KOB")
file_month(M, False)
undo_ok("budget.line, its month reopened", offers)

# ---------- payment.changed ----------
PAYT = ("payments", "payment_lines", "budget_lines", "statement_lines", "statement_line_payments")
write("made-up chart accounts", ("INSERT INTO gl_accounts (entity_id, code, name) VALUES (?, '6900-01', 'Sample sundry')", (KOB,)),
      ("INSERT INTO gl_accounts (entity_id, code, name) VALUES (?, '3100-01', 'Sample bank')", (KOB,)))
pid = j("post", "/api/payments", json={"entity_id": KOB, "month": M, "description": "Sample courier", "category": "other", "amount": 35,
                                       "account_id": A1, "due_date": day(12)})["id"]
write("the current account's GL code", ("UPDATE accounts SET gl_code = '3100-01' WHERE id = ?", (A1,)))
j("patch", f"/api/payments/{pid}", json={"entry": {"mode": "booked", "account": "6900-01"}})  # booked, with its bank line
before = snap(*PAYT)
r = j("patch", f"/api/payments/{pid}", json={"amount": 47.5})
check("payment.changed (amount): the two-line entry followed the amount",
      sorted((x["debit"], x["credit"]) for x in q("SELECT debit, credit FROM payment_lines WHERE payment_id = ?", (pid,))) == [(0, 47.5), (47.5, 0)],
      q("SELECT * FROM payment_lines WHERE payment_id = ?", (pid,)))
offers = offered("payment.changed (amount)", r, "payment.changed")
undo_ok("payment.changed (amount)", offers, "Sample courier is back as it was")
check("payment.changed (amount): the amount and its account lines are back as they were, byte for byte", snap(*PAYT) == before)
write("an estimate", ("UPDATE payments SET amount_is_estimate = 1 WHERE id = ?", (pid,)))
before = snap(*PAYT)
r = j("patch", f"/api/payments/{pid}", json={"amount_confirmed": True})
offers = offered("payment.changed (amount confirmed)", r, "payment.changed")
undo_ok("payment.changed (amount confirmed)", offers)
check("payment.changed (amount confirmed): an estimate again, byte for byte", snap(*PAYT) == before
      and q("SELECT amount_is_estimate FROM payments WHERE id = ?", (pid,))[0]["amount_is_estimate"] == 1)
for label, change in (("bank account", {"account_id": A2}), ("type", {"category": "utility"}),
                      ("description and due date", {"description": "Sample courier (express)", "due_date": day(14)}),
                      ("a note with the amount", {"notes": "A made-up note", "amount": 36})):
    before = snap(*PAYT)
    r = j("patch", f"/api/payments/{pid}", json=change)
    offers = offered(f"payment.changed ({label})", r, "payment.changed")
    undo_ok(f"payment.changed ({label})", offers)
    check(f"payment.changed ({label}): back as it was, byte for byte", snap(*PAYT) == before)
r = j("patch", f"/api/payments/{pid}", json={"amount": 38})
offers = offered("payment.changed (amount, again)", r, "payment.changed")
j("patch", f"/api/payments/{pid}", json={"notes": "Changed by hand since"})
undo_refused("payment.changed, the payment changed since", offers, "changed again since")
before = snap(*PAYT)
r = j("patch", f"/api/payments/{pid}", json={"amount": 39})
offers = offered("payment.changed (amount, filed)", r, "payment.changed")
file_month(M, True)
undo_refused("payment.changed, its month filed since", offers, "is filed for KOB")
file_month(M, False)
undo_ok("payment.changed, its month reopened", offers)
check("payment.changed: back as it was once the month was reopened, byte for byte", snap(*PAYT) == before)

# ---------- line.reexplained ----------
sid, = write("a made-up statement", ("INSERT INTO statements (account_id, month, imported_at) VALUES (?, ?, ?)", (A1, M, db.now())))
lid, = write("a made-up bank line", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status) "
                                     "VALUES (?, 1, ?, 'SAMPLE COURIER', -38, 0, 'unmatched')", (sid, day(6))))
j("post", f"/api/statement-lines/{lid}", json={"status": "no_docs", "note": "A made-up fee"})
before = snap(*PAYT)
r = j("post", f"/api/statement-lines/{lid}", json={"payment_id": pid})
check("line.reexplained: the line is linked to the payment now", q("SELECT payment_id FROM statement_lines WHERE id = ?", (lid,))[0]["payment_id"] == pid)
offers = offered("line.reexplained (linked)", r, "line.reexplained")
undo_ok("line.reexplained (linked)", offers, "The bank line is back as it was explained before")
check("line.reexplained (linked): the line, its links and the payment's paid date are back as before, byte for byte", snap(*PAYT) == before)
n_pay = len(q("SELECT id FROM payments"))
r = j("post", f"/api/statement-lines/{lid}", json={"create_payment": {"description": "Sample stamps", "category": "other"}})
offers = offered("line.reexplained (Create payment)", r, "line.reexplained")
undo_ok("line.reexplained (Create payment)", offers)
check("line.reexplained (Create payment): the payment made from it is gone and the line explained as before, byte for byte",
      snap(*PAYT) == before and len(q("SELECT id FROM payments")) == n_pay)
r = j("post", f"/api/statement-lines/{lid}", json={"create_payment": {"description": "Sample stamps", "category": "other"}})
offers = offered("line.reexplained (Create payment, again)", r, "line.reexplained")
made = q("SELECT payment_id FROM statement_lines WHERE id = ?", (lid,))[0]["payment_id"]
write("a made-up document on the payment", (DOC, (made, KOB, M, "receipt", "y.pdf", db.now())))
undo_refused("line.reexplained, a document put on the payment it made since", offers, "Something was put on this payment since")
write("the made-up document taken off again", ("DELETE FROM documents WHERE payment_id = ?", (made,)))

# a payment moved to another bank account takes it off its bank line there: the Undo links them again
j("post", f"/api/statement-lines/{lid}", json={"payment_id": pid})
before = snap(*PAYT)
r = j("patch", f"/api/payments/{pid}", json={"account_id": A2})
check("payment.changed (bank account, with a bank line): the line on the old account is left to explain",
      q("SELECT payment_id FROM statement_lines WHERE id = ?", (lid,))[0]["payment_id"] is None)
offers = offered("payment.changed (bank account, with a bank line)", r, "payment.changed")
undo_ok("payment.changed (bank account, with a bank line)", offers)
check("payment.changed (bank account, with a bank line): the payment, the line and its link are back, byte for byte", snap(*PAYT) == before)
lid2, = write("another made-up bank line", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status, note) "
                                            "VALUES (?, 2, ?, 'SAMPLE FEE', -2, 0, 'no_docs', 'A made-up fee')", (sid, day(7))))
r = j("post", f"/api/statement-lines/{lid2}", json={"status": "no_docs", "note": "A made-up bank charge"})
offers = offered("line.reexplained (its note)", r, "line.reexplained")
file_month(M, True)
undo_refused("line.reexplained, the statement's month filed since", offers, "is filed for KOB")
file_month(M, False)
undo_ok("line.reexplained, the month reopened", offers)
check("line.reexplained: the note is back", q("SELECT note FROM statement_lines WHERE id = ?", (lid2,))[0]["note"] == "A made-up fee")

# ---------- payee.saved, a payment of the recurring payment added since (review C2) ----------
# The Undo would delete the recurring payment while a payment added since by Add to month still names it: refused in plain
# words, as every refusal of an Undo is, not with the records' own (FOREIGN KEY constraint failed).
r = j("post", "/api/payees", json={"entity_id": KOB, "name": "Sample Window Services", "desc_template": "Sample services {month}",
                                   "category": "utility", "amount": 90, "due_day": 16, "account_id": A1})
offers = offered("payee.saved (added, then used)", r, "payee.saved")
j("post", f"/api/payees/{r['id']}/add-to-month", json={"month": db.shift_month(M, 1)})
used = snap(*REC)
undo_refused("payee.saved, a payment of it added since", offers, "A record added since uses one this change added")
check("payee.saved, a payment of it added since: the recurring payment and its payments are all still there", snap(*REC) == used)

# ---------- the trail ----------
con = db.connect()
try:
    v = audit.verify(con)
    rp = auditread.replay(con)
finally:
    con.close()
check("the hash chain checks out after all the undos", v["ok"], v["problems"])
check("...and every record agrees with the trail", rp["count"] == 0, rp["problems"][:3])
check("the README lists this test", "payment_saves_undo_test" in (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8"))

if failures:
    print(f"\n{len(failures)} FAILED")
    sys.exit(1)
print("\nAll payment saves undo checks passed.")
