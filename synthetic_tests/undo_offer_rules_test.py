"""When the server offers an Undo (slice 10, hrp/undo.py), on made-up records only.

Checks:
- the normal flows offer one: a payment added, its plain details saved (references, notes, a paid date typed in or empty before),
  a recurring payment added to a month already set up, a bank line waiting to be explained explained; and since batch 7 C2 (owner:
  "add undo"), put back row by row: a payment's amount, bank account or type changed, or its amount confirmed, a paid date the bank
  gave changed by hand (payment.changed), a bank line already explained explained again (line.reexplained), a recurring payment
  saved (payee.saved), a budget line added (budget.line);
- none is offered when the reverse couldn't put everything back: an Add to month that set the month up; a bank account made the
  cash book (the other account stops being it), or a new one added as the cash book while another was; a recurring payment put
  back (its payments come back into the months);
- the changes kept without Undo give no undo key: a payment removed, a bank line's link taken off (the page's own Undo of a line);
- SQL Linked, Created and Ignored keep their own Undo (POST /api/sql/entries/<id>/unlink and /unignore, no time limit): their
  replies carry no offer, and the page's Undo is kept in the trail with its reason "Undone from the message".

Run: .venv\\Scripts\\python -m synthetic_tests.undo_offer_rules_test
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-undo-offer-rules-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "TGM", "name": "Tempua Gemilang Sdn Bhd", "accounts": [{"label": "Gemilang current", "bank": "Sample Bank", "number": "000-552200-01"},
                                                                  {"label": "Gemilang payroll", "bank": "Sample Bank", "number": "000-552200-02"}]},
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


def offers(label, r, want):
    check(f"{label}: {'an Undo is offered' if want else 'no Undo is offered'}", bool(r.get("undo")) == want, r)


meta = j("get", "/api/meta")
TGM = meta["entities"][0]["id"]
A1, A2 = (a["id"] for a in meta["entities"][0]["accounts"])
M = db.current_cycle()
N = db.shift_month(M, 1)
day = lambda d: f"{M}-{d:02d}"
j("post", "/api/months/open", json={"entity_id": TGM, "month": M})


def payment(desc, **kw):
    return j("post", "/api/payments", json={"entity_id": TGM, "month": M, "description": desc, "category": "other", "amount": 40,
                                            "account_id": A1, "due_date": day(20), **kw})


# ---------- payments ----------
r = payment("Sample parcel")
offers("a payment added", r, True)
pid = r["id"]
offers("references and a note saved", j("patch", f"/api/payments/{pid}", json={"sql_ref": "PV-S1", "einvoice_ref": "E-S1", "notes": "x"}), True)
offers("a paid date typed in where there was none", j("patch", f"/api/payments/{pid}", json={"paid_date": day(5)}), True)
offers("a paid date typed in changed again", j("patch", f"/api/payments/{pid}", json={"paid_date": day(6)}), True)
offers("the amount changed", j("patch", f"/api/payments/{pid}", json={"amount": 41}), True)
write("an estimate", ("UPDATE payments SET amount_is_estimate = 1 WHERE id = ?", (pid,)))  # one already confirmed changes nothing: no Undo
offers("the amount confirmed", j("patch", f"/api/payments/{pid}", json={"amount_confirmed": True}), True)
offers("the bank account changed", j("patch", f"/api/payments/{pid}", json={"account_id": A2}), True)
offers("the type changed", j("patch", f"/api/payments/{pid}", json={"category": "utility"}), True)
offers("a note saved with the amount", j("patch", f"/api/payments/{pid}", json={"notes": "y", "amount": 42}), True)
pid_b = payment("Sample bank-dated")["id"]
write("a paid date from the bank", ("UPDATE payments SET paid_date = ?, paid_source = 'bank' WHERE id = ?", (day(3), pid_b)))
offers("a paid date the bank gave, changed by hand", j("patch", f"/api/payments/{pid_b}", json={"paid_date": day(4)}), True)
offers("a payment removed", j("delete", f"/api/payments/{pid_b}"), False)

# ---------- Add to month ----------
pay = j("post", "/api/payees", json={"entity_id": TGM, "name": "Sample Pest Control", "desc_template": "Sample pest control {month}",
                                     "category": "utility", "amount": 90, "due_day": 15, "account_id": A1})
offers("a recurring payment saved", pay, True)
payee = pay.get("id") or q("SELECT id FROM payees WHERE name = 'Sample Pest Control'")[0]["id"]
for p in q("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (payee, M)):
    j("delete", f"/api/payments/{p['id']}")
offers("added to a month already set up", j("post", f"/api/payees/{payee}/add-to-month", json={"month": M}), True)
r = j("post", f"/api/payees/{payee}/add-to-month", json={"month": N})
offers("added to a month it set up", r, False)
check("...that month was set up by it", r.get("opened") is True, r)

# ---------- bank lines ----------
# on the payment's bank account now (A2, changed above): a line links only to a payment of its own account or none (review R21)
sid, = write("a made-up statement", ("INSERT INTO statements (account_id, month, imported_at) VALUES (?, ?, ?)", (A2, M, db.now())))
l1, l2 = write("two made-up lines", *[("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status) "
                                       "VALUES (?, ?, ?, ?, ?, 0, 'unmatched')", (sid, n, day(n + 2), f"SAMPLE LINE {n}", -40)) for n in (1, 2)])
offers("a line waiting, explained as needing no documents", j("post", f"/api/statement-lines/{l1}", json={"status": "no_docs", "note": "Fee"}), True)
offers("...explained again another way", j("post", f"/api/statement-lines/{l1}", json={"payment_id": pid}), True)
offers("a line waiting, linked to a payment", j("post", f"/api/statement-lines/{l2}", json={"payment_id": pid}), True)
offers("a line's link taken off (today's Undo of a line, never offered again)", j("post", f"/api/statement-lines/{l2}", json={"payment_id": None}), False)

# ---------- the cash book ----------
cash = {r["id"]: r["cash_book"] for r in q("SELECT id, cash_book FROM accounts WHERE entity_id = ?", (TGM,))}
check("the company's first ringgit account is its cash book", cash[A1] == 1 and cash[A2] == 0, cash)
offers("another account made the cash book (the first stops being it)", j("patch", f"/api/setup/accounts/{A2}", json={"fields": {"cash_book": True}}), False)
offers("an account's bank saved", j("patch", f"/api/setup/accounts/{A1}", json={"fields": {"bank": "Another Sample Bank"}}), True)
offers("an account added, not the cash book", j("post", "/api/setup/accounts", json={"entity_id": TGM, "fields": {"label": "Gemilang dollar", "bank": "Sample Bank", "currency": "USD"}}), True)

# ---------- a recurring payment put back ----------
gone = j("post", "/api/payees", json={"entity_id": TGM, "name": "Sample Window Washing", "desc_template": "Sample windows {month}",
                                      "category": "utility", "amount": 30, "due_day": 10, "account_id": A1})
gid = gone.get("id") or q("SELECT id FROM payees WHERE name = 'Sample Window Washing'")[0]["id"]
for p in q("SELECT id FROM payments WHERE payee_id = ?", (gid,)):
    j("delete", f"/api/payments/{p['id']}")
j("delete", f"/api/payees/{gid}", json={"reason": "A made-up reason"})
row = q("SELECT id FROM audit_row WHERE tbl = 'payees' AND row_key = ? AND op = 'delete'", (str(gid),))
if row:
    offers("a recurring payment put back", j("post", f"/api/setup/restore/{row[0]['id']}", json={"reason": "A made-up reason"}), False)
else:
    check("a recurring payment deleted is in the trail", False, "no delete row")

# ---------- a budget line (batch 7 C2) ----------
j("post", "/api/budget/setup", json={"entity_id": TGM, "month": M})
offers("a budget line added", j("post", "/api/budget/lines", json={"entity_id": TGM, "month": M, "description": "Sample line", "amount": 5, "currency": "MYR"}), True)

# ---------- SQL keeps its own Undo ----------
imp, = write("a made-up SQL import", ("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'sample.xlsx', ?, 1, 0)", (TGM, db.now())))
sqe, = write("a made-up SQL voucher", ("INSERT INTO sql_entries (import_id, entity_id, doc_no, doc_date, description, amount, direction, kind, status) "
                                       "VALUES (?, ?, 'PV-SAMPLE-9', ?, 'Sample parcel', 40, 'out', 'payment', 'unlinked')", (imp, TGM, day(5))))
r = j("post", f"/api/sql/entries/{sqe}", json={"payment_id": pid})
offers("an SQL voucher linked (it keeps its own Undo)", r, False)
r = j("post", f"/api/sql/entries/{sqe}/unlink", json={"reason": "Undone from the message"})
t = q("SELECT * FROM audit_tx ORDER BY id DESC LIMIT 1")[0]
check("the SQL link's Undo is kept: unlinked through /unlink, with 'removed' in the reply, its reason in the trail",
      r.get("ok") and "removed" in r and "undo" not in r and t["route"] == "/api/sql/entries/<int:sid>/unlink" and t["reason"] == "Undone from the message",
      (r, dict(t)))
j("post", f"/api/sql/entries/{sqe}", json={"status": "ignored"})
r = j("post", f"/api/sql/entries/{sqe}/unignore", json={"reason": "Undone from the message"})
t = q("SELECT * FROM audit_tx ORDER BY id DESC LIMIT 1")[0]
check("the SQL Ignore's Undo is kept: /unignore, its reason in the trail", r.get("ok") and t["reason"] == "Undone from the message", (r, dict(t)))
src = (Path(__file__).resolve().parent.parent / "static" / "js" / "pages" / "sql.js").read_text(encoding="utf-8")
check("the SQL page's Undos send that reason", src.count('reason: "Undone from the message"') >= 2)

if failures:
    print(f"\n{len(failures)} FAILED")
    sys.exit(1)
print("\nAll undo offer rule checks passed.")
